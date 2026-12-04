"use strict";

const assert = require("node:assert/strict");
const { webcrypto } = require("node:crypto");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(path.join(__dirname, "../app/offline-vault.js"), "utf8");
const passphrase = "offline purple kettle";

function indexedDatabase() {
  let tail = Promise.resolve();
  let values = new Map();
  let initialized = false;
  let failure = false;

  const database = {
    createObjectStore() {},
    close() {},
    transaction() {
      const previous = tail;
      let finish;
      tail = new Promise((resolve) => { finish = resolve; });
      let next;
      let aborted = false;
      let writing = false;
      let remaining = 0;
      const transaction = {
        abort() { aborted = true; },
        objectStore() {
          return {
            get(key) {
              assert.ok(key === "workouts" || key === "drafts");
              const request = {};
              remaining++;
              previous.then(() => {
                next ??= new Map(values);
                request.result = structuredClone(next.get(key));
                request.onsuccess?.();
                if (--remaining) return;
                if (aborted || (writing && failure)) {
                  failure = false;
                  transaction.onabort();
                } else {
                  values = next;
                  transaction.oncomplete();
                }
                finish();
              });
              return request;
            },
            put(envelope, key) {
              assert.ok(key === "workouts" || key === "drafts");
              writing = true;
              next.set(key, structuredClone(envelope));
            },
            delete(key) {
              assert.ok(key === "workouts" || key === "drafts");
              writing = true;
              next.delete(key);
            }
          };
        }
      };
      return transaction;
    }
  };
  return {
    inspect(key = "workouts") { return values.get(key); },
    replaceRecord(key, entry) { values.set(key, entry); },
    failNextWrite() { failure = true; },
    indexedDB: {
      open(name, version) {
        assert.equal(name, "fitness-log-offline");
        assert.equal(version, 1);
        const request = { result: database };
        queueMicrotask(() => {
          if (!initialized) {
            request.onupgradeneeded();
            initialized = true;
          }
          request.onsuccess();
        });
        return request;
      }
    }
  };
}

function load(database, isSecureContext = true) {
  const window = { isSecureContext, crypto: webcrypto, indexedDB: database.indexedDB };
  vm.runInNewContext(source, { window, Uint8Array, TextEncoder, TextDecoder }, { filename: "offline-vault.js" });
  return window.FitnessOfflineVault;
}

function code(expected) {
  return (error) => error.name === "OfflineVaultError" && error.code === expected;
}

async function drafts(handle) {
  return JSON.parse(JSON.stringify(await handle.readDrafts()));
}

test("stores the state encrypted and reopens it after restarting the app", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const state = { routines: [{ name: "private raised calf routine" }], workouts: [17] };
  assert.equal(vault.available(), true);
  assert.equal(await vault.exists(), false);
  const handle = await vault.create(passphrase, state);
  assert.equal(await vault.exists(), true);
  const initial = database.inspect();
  const stored = JSON.stringify(initial);
  assert.doesNotMatch(stored, /passphrase|routines|workouts|private raised calf routine|offline purple kettle/);
  assert.equal(initial.salt.length, 16);
  assert.equal(initial.iv.length, 12);
  assert.equal(initial.revision, 0);
  const detached = await handle.read();
  detached.workouts.push(8);
  assert.equal(JSON.stringify(await handle.read()), JSON.stringify(state));
  await handle.write({ ...state, workouts: [19] });
  assert.notDeepEqual(database.inspect().iv, initial.iv);
  assert.equal(database.inspect().revision, 1);
  handle.close();
  await assert.rejects(handle.read(), code("closed"));
  await assert.rejects(handle.write(state), code("closed"));
  const reopened = await load(database).unlock(passphrase);
  assert.equal(JSON.stringify(await reopened.read()), JSON.stringify({ ...state, workouts: [19] }));
});

test("rejects a wrong key, authenticated metadata changes, and malformed envelopes", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  await vault.create(passphrase, {});
  await assert.rejects(vault.unlock("wrong but long enough"), code("unlock"));
  const envelope = database.inspect();
  envelope.revision += 1;
  await assert.rejects(vault.unlock(passphrase), code("unlock"));
  envelope.revision -= 1;
  envelope.ciphertext[0] ^= 0x80;
  await assert.rejects(vault.unlock(passphrase), code("unlock"));
  envelope.iv = new Uint8Array(2);
  await assert.rejects(vault.unlock(passphrase), code("format"));
  assert.equal(await vault.exists(), true);
  await assert.rejects(vault.create(passphrase, {}), code("exists"));
});

test("commits one concurrent change and preserves that change against a stale tab", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const first = await vault.create(passphrase, { reps: 12 });
  const second = await load(database).unlock(passphrase);
  const outcomes = await Promise.allSettled([first.write({ reps: 14 }), second.write({ reps: 18 })]);
  assert.equal(outcomes.filter(({ status }) => status === "fulfilled").length, 1);
  assert.ok(code("conflict")(outcomes.find(({ status }) => status === "rejected").reason));
  assert.equal(database.inspect().revision, 1);
  const result = await vault.unlock(passphrase);
  const winner = outcomes[0].status === "fulfilled" ? 14 : 18;
  assert.equal((await result.read()).reps, winner);
  assert.equal(await first.storageStatus(), "current");
  assert.equal(await second.storageStatus(), "current");
});

test("blocks older handles from reviving a removed or replaced vault", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const old = await vault.create(passphrase, {});
  await vault.remove();
  assert.equal(await old.storageStatus(), "removed");
  await assert.rejects(old.write({ reps: 9 }), code("conflict"));
  await assert.rejects(old.reopen(), code("replaced"));
  await assert.rejects(vault.unlock(passphrase), code("missing"));
  const replacement = await vault.create(passphrase, { reps: 20 });
  assert.equal(await old.storageStatus(), "replaced");
  assert.equal(await replacement.storageStatus(), "current");
  await assert.rejects(old.write({ reps: 9 }), code("conflict"));
  await assert.rejects(old.reopen(), code("replaced"));
  assert.equal((await replacement.read()).reps, 20);
  old.close();
  await assert.rejects(old.storageStatus(), code("closed"));
});

test("reopening the same vault pairs the latest plaintext with its own CAS revision", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const winner = await vault.create(passphrase, { reps: 4 });
  const stale = await vault.unlock(passphrase);
  await winner.write({ reps: 7 });

  const rebuilt = await stale.reopen();
  assert.equal((await stale.read()).reps, 4);
  await assert.rejects(stale.write({ reps: 11 }), code("conflict"));
  assert.equal((await rebuilt.read()).reps, 7);
  stale.close();
  await assert.rejects(stale.reopen(), code("closed"));
  await rebuilt.write({ reps: 11 });
  assert.equal((await rebuilt.read()).reps, 11);
  assert.equal(database.inspect().revision, 2);
});

test("a failed IndexedDB write leaves the previous ciphertext and handle state intact", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  database.failNextWrite();
  await assert.rejects(vault.create(passphrase, { reps: 10 }), code("storage"));
  assert.equal(await vault.exists(), false);
  const handle = await vault.create(passphrase, { reps: 10 });
  const previous = database.inspect();
  database.failNextWrite();
  await assert.rejects(handle.write({ reps: 31 }), code("storage"));
  assert.equal(database.inspect(), previous);
  assert.equal((await handle.read()).reps, 10);
  await handle.write({ reps: 11 });
  assert.equal((await (await vault.unlock(passphrase)).read()).reps, 11);
});

test("rejects plaintext fallback, short passphrases, and invalid or oversized state", async () => {
  const database = indexedDatabase();
  const insecure = load(database, false);
  assert.equal(insecure.available(), false);
  await assert.rejects(insecure.create(passphrase, {}), code("unavailable"));
  const vault = load(database);
  await assert.rejects(vault.create("1234", {}), code("passphrase"));
  const handle = await vault.create(passphrase, {});
  await assert.rejects(handle.write([]), code("format"));
  await assert.rejects(handle.write({ text: "é".repeat(4 * 1024 * 1024) }), code("format"));
  assert.equal(database.inspect().revision, 0);
});

test("an encrypted offline copy can keep several MiB of routine plan data", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const state = { plan: "é".repeat(1_600_000), pending: {} };
  const handle = await vault.create(passphrase, state);
  assert.ok(database.inspect().ciphertext.length > 2 * 1024 * 1024);
  handle.close();
  const reopened = await load(database).unlock(passphrase);
  assert.equal((await reopened.read()).plan, state.plan);
});

test("stores drafts independently and authenticates a distinct ciphertext domain", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const handle = await vault.create(passphrase, { reps: 12 });
  const initial = database.inspect();
  assert.deepEqual(await drafts(handle), {});
  assert.equal(database.inspect("drafts"), undefined);

  const id = "2026-11-30:monday";
  const draft = { note: "synthetic note for a draft", set: { reps: 13 } };
  const version = await handle.saveDraft(id, draft, { expectedVersion: null });
  draft.set.reps = 22;
  assert.match(version, /^[0-9a-f]{32}$/);
  const envelope = database.inspect("drafts");
  assert.equal(database.inspect(), initial);
  assert.equal(envelope.id, initial.id);
  assert.equal(envelope.revision, 0);
  assert.notDeepEqual(envelope.iv, initial.iv);
  assert.doesNotMatch(JSON.stringify(envelope), /2026-11-30|monday|synthetic note|reps|version/);
  assert.doesNotMatch(JSON.stringify(envelope), new RegExp(version));
  assert.equal((await handle.readDrafts())[id].draft.set.reps, 13);
  assert.equal((await handle.read()).reps, 12);

  database.replaceRecord("drafts", structuredClone(initial));
  await assert.rejects(handle.readDrafts(), code("format"));
  database.replaceRecord("drafts", { ...envelope, revision: 1 });
  await assert.rejects(handle.readDrafts(), code("format"));
  database.replaceRecord("drafts", envelope);
  handle.close();
  await assert.rejects(handle.readDrafts(), code("closed"));
  await assert.rejects(handle.saveDraft(id, {}, { expectedVersion: version }), code("closed"));
  await assert.rejects(handle.deleteDraft(id, { expectedVersion: version }), code("closed"));
  const reopened = await load(database).unlock(passphrase);
  assert.deepEqual(await drafts(reopened), { [id]: { version, draft: { note: draft.note, set: { reps: 13 } } } });
});

test("different tabs merge independent drafts and stale same-ID versions cannot overwrite or remove them", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const first = await vault.create(passphrase, {});
  const second = await load(database).unlock(passphrase);
  const [monday, tuesday] = await Promise.all([
    first.saveDraft("monday", { reps: 8 }, { expectedVersion: null }),
    second.saveDraft("tuesday", { reps: 9 }, { expectedVersion: null })
  ]);
  assert.deepEqual(await drafts(second), {
    monday: { version: monday, draft: { reps: 8 } },
    tuesday: { version: tuesday, draft: { reps: 9 } }
  });
  assert.equal(database.inspect().revision, 0);
  assert.equal(database.inspect("drafts").revision, 1);
  const outcomes = await Promise.allSettled([
    first.saveDraft("monday", { reps: 16 }, { expectedVersion: monday }),
    second.saveDraft("monday", { reps: 18 }, { expectedVersion: monday })
  ]);
  assert.equal(outcomes.filter(({ status }) => status === "fulfilled").length, 1);
  assert.ok(code("draft-conflict")(outcomes.find(({ status }) => status === "rejected").reason));
  const winner = (await second.readDrafts()).monday;
  await assert.rejects(first.deleteDraft("monday", { expectedVersion: monday }), code("draft-conflict"));
  await second.deleteDraft("monday", { expectedVersion: winner.version });
  const recreated = await first.saveDraft("monday", { reps: 7 }, { expectedVersion: null });
  assert.notEqual(recreated, winner.version);
  await assert.rejects(second.saveDraft("monday", { reps: 20 }, { expectedVersion: winner.version }), code("draft-conflict"));
  assert.equal((await first.readDrafts()).tuesday.version, tuesday);
});

test("journaling consumes only its exact draft and aborts both records together", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const first = await vault.create(passphrase, { reps: 0 });
  const second = await load(database).unlock(passphrase);
  const selected = await first.saveDraft("monday", { reps: 6 }, { expectedVersion: null });
  const unrelated = await second.saveDraft("tuesday", { reps: 8 }, { expectedVersion: null });
  const before = database.inspect();
  const beforeDrafts = database.inspect("drafts");
  database.failNextWrite();
  const consumeDraft = { id: "monday", expectedVersion: selected };
  await assert.rejects(first.write({ reps: 6 }, { consumeDraft }), code("storage"));
  assert.equal(database.inspect(), before);
  assert.equal(database.inspect("drafts"), beforeDrafts);
  assert.equal((await first.read()).reps, 0);
  assert.equal((await first.readDrafts()).monday.version, selected);

  const [, newest] = await Promise.all([
    first.write({ reps: 6 }, { consumeDraft }),
    second.saveDraft("tuesday", { reps: 10 }, { expectedVersion: unrelated })
  ]);
  assert.equal((await first.read()).reps, 6);
  assert.deepEqual(await drafts(first), { tuesday: { version: newest, draft: { reps: 10 } } });
  assert.equal(database.inspect().revision, 1);
  assert.equal(database.inspect("drafts").revision, 3);
  await assert.rejects(first.write({ reps: 99 }, { consumeDraft }), code("draft-conflict"));
  assert.equal((await first.read()).reps, 6);
});

test("protects the newer journal and edited draft separately during consumption", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const first = await vault.create(passphrase, { reps: 0 });
  const second = await load(database).unlock(passphrase);
  const original = await first.saveDraft("monday", { reps: 6 }, { expectedVersion: null });
  const changed = await second.saveDraft("monday", { reps: 9 }, { expectedVersion: original });
  const beforeDrafts = database.inspect("drafts");
  await assert.rejects(first.write({ reps: 6 }, { consumeDraft: { id: "monday", expectedVersion: original } }), code("draft-conflict"));
  assert.equal(database.inspect().revision, 0);
  assert.equal(database.inspect("drafts"), beforeDrafts);

  await second.write({ reps: 3 });
  await assert.rejects(first.write({ reps: 9 }, { consumeDraft: { id: "monday", expectedVersion: changed } }), code("conflict"));
  assert.equal(database.inspect("drafts"), beforeDrafts);
  const latest = await first.reopen();
  assert.equal((await latest.read()).reps, 3);
  assert.equal((await latest.readDrafts()).monday.version, changed);
  await latest.write({ reps: 9 }, { consumeDraft: { id: "monday", expectedVersion: changed } });
  assert.deepEqual(await drafts(latest), {});
});

test("removes both encrypted records and clears ciphertext abandoned by an older client", async () => {
  const database = indexedDatabase();
  const vault = load(database);
  const first = await vault.create(passphrase, {});
  const firstVersion = await first.saveDraft("monday", { reps: 8 }, { expectedVersion: null });
  database.failNextWrite();
  await assert.rejects(vault.remove(), code("storage"));
  assert.equal(await first.storageStatus(), "current");
  assert.equal((await first.readDrafts()).monday.version, firstVersion);

  await vault.remove();
  assert.equal(database.inspect("drafts"), undefined);
  await assert.rejects(first.readDrafts(), code("replaced"));
  await assert.rejects(first.saveDraft("monday", {}, { expectedVersion: firstVersion }), code("replaced"));
  const second = await vault.create(passphrase, {});
  const oldVersion = await second.saveDraft("monday", { reps: 7 }, { expectedVersion: null });
  // An older loaded app can remove just the original journal record.
  database.replaceRecord("workouts", undefined);
  const replacement = await vault.create(passphrase, {});
  assert.equal(database.inspect("drafts"), undefined);
  assert.deepEqual(await drafts(replacement), {});
  await assert.rejects(second.deleteDraft("monday", { expectedVersion: oldVersion }), code("replaced"));
});

test("bounds draft IDs, record count, and UTF-8 bytes without replacing existing drafts", async () => {
  const database = indexedDatabase();
  const handle = await load(database).create(passphrase, {});
  await assert.rejects(handle.saveDraft("monday", {}), code("format"));
  await assert.rejects(handle.saveDraft("monday bad", {}, { expectedVersion: null }), code("format"));
  await assert.rejects(handle.saveDraft("monday", [], { expectedVersion: null }), code("format"));
  await assert.rejects(handle.saveDraft("monday", { note: "é".repeat(1024 * 1024) }, { expectedVersion: null }), code("format"));
  await assert.rejects(handle.write({}, { consumeDraft: { id: "monday", expectedVersion: null } }), code("format"));
  const large = { note: "é".repeat(950_000) };
  const version = await handle.saveDraft("d0", large, { expectedVersion: null });
  await handle.saveDraft("d1", large, { expectedVersion: null });
  const previous = database.inspect("drafts");
  await assert.rejects(handle.saveDraft("d2", large, { expectedVersion: null }), code("format"));
  assert.equal(database.inspect("drafts"), previous);
  await handle.deleteDraft("d0", { expectedVersion: version });
  for (let index = 2; index <= 12; index++) {
    await handle.saveDraft(`d${index}`, { reps: index }, { expectedVersion: null });
  }
  await assert.rejects(handle.saveDraft("d13", { reps: 13 }, { expectedVersion: null }), code("format"));
  assert.equal(Object.keys(await handle.readDrafts()).length, 12);
});
