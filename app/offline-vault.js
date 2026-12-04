"use strict";

(function (window) {
  const database = "fitness-log-offline";
  const storeName = "vault";
  const recordKey = "workouts";
  const draftsKey = "drafts";
  const format = 1;
  const maximumBytes = 8 * 1024 * 1024;
  const maximumDraftsBytes = 4 * 1024 * 1024;
  const maximumDraftBytes = 2 * 1024 * 1024;
  const maximumDrafts = 12;
  const maximumRevision = 0xffffffff;
  const copyKeys = [recordKey, draftsKey];
  const draftIdPattern = /^[a-zA-Z0-9._:-]{1,128}$/;
  const versionPattern = /^[0-9a-f]{32}$/;
  const workFactor = 600_000;

  class OfflineVaultError extends Error {
    constructor(code, message) {
      super(message);
      this.name = "OfflineVaultError";
      this.code = code;
    }
  }

  function storageError() {
    return new OfflineVaultError("storage", "This browser could not store offline workouts.");
  }

  function formatError() {
    return new OfflineVaultError("format", "The offline workout data is invalid or too large.");
  }

  function writeConflict() {
    return new OfflineVaultError("conflict", "This offline vault changed in another tab. Lock it and unlock it again to see the latest workouts.");
  }

  function draftConflict() {
    return new OfflineVaultError("draft-conflict", "The offline draft changed in another tab. Reopen the draft to see the latest version.");
  }

  function available() {
    try {
      return Boolean(window.isSecureContext && window.crypto?.subtle && window.indexedDB);
    } catch {
      return false;
    }
  }

  function openDatabase() {
    if (!available()) {
      throw new OfflineVaultError("unavailable", "Offline workout storage needs HTTPS or localhost and browser storage.");
    }
    return new Promise((resolve, reject) => {
      let blocked = false;
      try {
        const request = window.indexedDB.open(database, 1);
        request.onupgradeneeded = () => request.result.createObjectStore(storeName);
        request.onerror = () => reject(storageError());
        request.onblocked = () => {
          blocked = true;
          reject(storageError());
        };
        request.onsuccess = () => {
          const connection = request.result;
          connection.onversionchange = () => connection.close();
          if (blocked) connection.close();
          else resolve(connection);
        };
      } catch {
        reject(storageError());
      }
    });
  }

  async function access(keys = [recordKey], replace) {
    const connection = await openDatabase();
    try {
      return await new Promise((resolve, reject) => {
        let current;
        let failure;
        try {
          // A read and its replacement occur in the same IndexedDB transaction.
          const transaction = replace
            ? connection.transaction(storeName, "readwrite", { durability: "strict" })
            : connection.transaction(storeName, "readonly");
          transaction.oncomplete = () => resolve(current);
          transaction.onabort = () => reject(failure ?? storageError());
          const store = transaction.objectStore(storeName);
          const requests = keys.map((key) => store.get(key));
          // IndexedDB processes these requests in order, within the same transaction.
          requests.at(-1).onsuccess = () => {
            current = Object.fromEntries(keys.map((key, index) => [key, requests[index].result]));
            if (!replace) return;
            try {
              for (const [key, next] of Object.entries(replace(current))) {
                if (next === null) store.delete(key);
                else store.put(next, key);
              }
            } catch (error) {
              failure = error instanceof OfflineVaultError ? error : storageError();
              transaction.abort();
            }
          };
        } catch {
          reject(storageError());
        }
      });
    } finally {
      connection.close();
    }
  }

  async function exists() {
    return (await access()).workouts !== undefined;
  }

  function passphraseBytes(value, creating) {
    if (typeof value !== "string" || value.length > 1024 || !value.length ||
        (creating && (Array.from(value.normalize("NFC")).length < 12 || !value.trim()))) {
      throw new OfflineVaultError("passphrase", "Enter an offline passphrase with at least 12 characters.");
    }
    return new TextEncoder().encode(value.normalize("NFC"));
  }

  async function deriveKey(passphrase, salt) {
    try {
      const key = await window.crypto.subtle.importKey("raw", passphrase, "PBKDF2", false, ["deriveKey"]);
      return await window.crypto.subtle.deriveKey(
        { name: "PBKDF2", salt, iterations: workFactor, hash: "SHA-256" },
        key, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]
      );
    } finally {
      passphrase.fill(0);
    }
  }

  function randomBytes(length) {
    return window.crypto.getRandomValues(new Uint8Array(length));
  }

  function randomVersion() {
    return Array.from(randomBytes(16), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  function parseState(serialized) {
    try {
      const state = JSON.parse(serialized);
      if (state && typeof state === "object" && !Array.isArray(state)) return state;
    } catch { /* Invalid serialized state. */ }
    throw formatError();
  }

  function serialize(state, limit = maximumBytes) {
    let text;
    try {
      text = JSON.stringify(state);
    } catch {
      throw formatError();
    }
    if (typeof text !== "string" || text.length > limit) throw formatError();
    parseState(text);
    const bytes = new TextEncoder().encode(text);
    if (bytes.length > limit) {
      bytes.fill(0);
      throw formatError();
    }
    return { text, bytes };
  }

  function checkEnvelope(envelope, limit = maximumBytes) {
    if (!envelope || envelope.format !== format ||
        typeof envelope.id !== "string" || !versionPattern.test(envelope.id) ||
        !Number.isInteger(envelope.revision) || envelope.revision < 0 || envelope.revision > maximumRevision ||
        !(envelope.salt instanceof Uint8Array) || envelope.salt.length !== 16 ||
        !(envelope.iv instanceof Uint8Array) || envelope.iv.length !== 12 ||
        !(envelope.ciphertext instanceof Uint8Array) ||
        envelope.ciphertext.length < 18 || envelope.ciphertext.length > limit + 16) {
      throw formatError();
    }
  }

  function algorithm(id, revision, iv, domain) {
    const prefix = domain === draftsKey ? "Fitness Log offline workout drafts" : "Fitness Log offline vault";
    const additionalData = new TextEncoder().encode(`${prefix}/${format}/${id}/${revision}`);
    return { name: "AES-GCM", iv, additionalData, tagLength: 128 };
  }

  async function encrypt(key, id, revision, salt, plaintext, domain = recordKey) {
    const iv = randomBytes(12);
    try {
      const ciphertext = new Uint8Array(await window.crypto.subtle.encrypt(algorithm(id, revision, iv, domain), key, plaintext));
      return { format, id, revision, salt, iv, ciphertext };
    } finally {
      plaintext.fill(0);
    }
  }

  async function decrypt(key, { id, revision, iv, ciphertext }, domain = recordKey) {
    let plaintext;
    try {
      plaintext = new Uint8Array(await window.crypto.subtle.decrypt(algorithm(id, revision, iv, domain), key, ciphertext));
    } catch {
      if (domain === draftsKey) throw formatError();
      throw new OfflineVaultError("unlock", "The passphrase could not unlock these offline workouts.");
    }
    try {
      const text = new TextDecoder("utf-8", { fatal: true }).decode(plaintext);
      parseState(text);
      return text;
    } catch {
      throw formatError();
    } finally {
      plaintext.fill(0);
    }
  }

  function checkDraftTarget(id, version) {
    if (typeof id !== "string" || !draftIdPattern.test(id) ||
        (version !== null && (typeof version !== "string" || !versionPattern.test(version)))) {
      throw formatError();
    }
  }

  function draftEntries(text) {
    const entries = parseState(text);
    if (Object.keys(entries).length > maximumDrafts) throw formatError();
    for (const [id, entry] of Object.entries(entries)) {
      if (!entry || typeof entry.version !== "string" || !entry.draft ||
          typeof entry.draft !== "object" || Array.isArray(entry.draft)) throw formatError();
      checkDraftTarget(id, entry.version);
    }
    return entries;
  }

  function sameBytes(left, right) {
    return left instanceof Uint8Array && left.length === right.length &&
      left.every((byte, index) => byte === right[index]);
  }

  function sameDraftEnvelope(current, previous) {
    if (previous === undefined) return current === undefined;
    return current?.format === previous.format && current.id === previous.id && current.revision === previous.revision &&
      sameBytes(current.salt, previous.salt) && sameBytes(current.iv, previous.iv) &&
      sameBytes(current.ciphertext, previous.ciphertext);
  }

  function handle(key, envelope, serialized) {
    const { id, salt } = envelope;
    let revision = envelope.revision;

    function checkOpen() {
      if (!key) throw new OfflineVaultError("closed", "Unlock offline workouts before using the vault.");
    }

    function checkCopy(current) {
      checkOpen();
      if (current?.id !== id) {
        throw new OfflineVaultError("replaced", "The offline copy was replaced or removed in another tab.");
      }
    }

    function checkWrite(current, expected) {
      checkOpen();
      if (current?.id !== id || current.revision !== expected) throw writeConflict();
    }

    async function readDraftState(write) {
      checkOpen();
      const { workouts, drafts } = await access(copyKeys);
      if (write) checkWrite(workouts, write.expected);
      else checkCopy(workouts);
      if (drafts === undefined) return { drafts, entries: {} };
      checkEnvelope(drafts, maximumDraftsBytes);
      if (drafts.id !== id) throw formatError();
      const entries = draftEntries(await decrypt(key, drafts, draftsKey));
      checkOpen();
      return { drafts, entries };
    }

    async function updateDraft(draftId, expectedVersion, entry, write) {
      for (let attempt = 0; attempt < 8; attempt++) {
        const { drafts, entries } = await readDraftState(write);
        const previous = Object.hasOwn(entries, draftId) ? entries[draftId].version : null;
        if (previous !== expectedVersion) throw draftConflict();
        if (!entry && previous === null) return;
        const nextEntries = { ...entries, [draftId]: entry };
        if (!entry) delete nextEntries[draftId];
        const draftRevision = drafts?.revision ?? -1;
        if (Object.keys(nextEntries).length > maximumDrafts || draftRevision >= maximumRevision) throw formatError();
        const { bytes } = serialize(nextEntries, maximumDraftsBytes);
        const nextDrafts = await encrypt(key, id, draftRevision + 1, salt, bytes, draftsKey);
        let applied = false;
        await access(copyKeys, (current) => {
          if (write) checkWrite(current.workouts, write.expected);
          else checkCopy(current.workouts);
          if (!sameDraftEnvelope(current.drafts, drafts)) return {};
          applied = true;
          return write ? { workouts: write.next, drafts: nextDrafts } : { drafts: nextDrafts };
        });
        if (applied) return entry?.version;
      }
      throw new OfflineVaultError("draft-busy", "Other tabs are saving offline drafts. Try again.");
    }

    return {
      async read() {
        checkOpen();
        return parseState(serialized);
      },
      async storageStatus() {
        checkOpen();
        const { workouts: current } = await access();
        checkOpen();
        if (current === undefined) return "removed";
        return current?.id === id ? "current" : "replaced";
      },
      async reopen() {
        checkOpen();
        const { workouts: current } = await access();
        checkCopy(current);
        checkEnvelope(current);
        if (current.revision < revision) throw formatError();
        const text = current.revision === revision ? serialized : await decrypt(key, current);
        checkOpen();
        return handle(key, current, text);
      },
      async readDrafts() {
        return (await readDraftState()).entries;
      },
      async saveDraft(draftId, draft, { expectedVersion } = {}) {
        checkOpen();
        checkDraftTarget(draftId, expectedVersion);
        const { text, bytes } = serialize(draft, maximumDraftBytes);
        bytes.fill(0);
        return updateDraft(draftId, expectedVersion, { version: randomVersion(), draft: parseState(text) });
      },
      async deleteDraft(draftId, { expectedVersion } = {}) {
        checkOpen();
        checkDraftTarget(draftId, expectedVersion);
        await updateDraft(draftId, expectedVersion);
      },
      async write(state, { consumeDraft } = {}) {
        checkOpen();
        const draftId = consumeDraft?.id;
        const draftVersion = consumeDraft?.expectedVersion;
        if (consumeDraft !== undefined) {
          if (draftVersion === null) throw formatError();
          checkDraftTarget(draftId, draftVersion);
        }
        const expected = revision;
        if (expected >= maximumRevision) throw formatError();
        const { text, bytes } = serialize(state);
        const next = await encrypt(key, id, expected + 1, salt, bytes);
        checkOpen();
        if (consumeDraft) {
          await updateDraft(draftId, draftVersion, undefined, { expected, next });
        } else {
          await access([recordKey], ({ workouts }) => {
            checkWrite(workouts, expected);
            return { workouts: next };
          });
        }
        if (key) {
          revision = next.revision;
          serialized = text;
        }
      },
      close() {
        key = null;
        serialized = null;
      }
    };
  }

  async function create(passphrase, state) {
    if (await exists()) {
      throw new OfflineVaultError("exists", "There is already an offline workout vault on this browser.");
    }
    const salt = randomBytes(16);
    const id = randomVersion();
    const key = await deriveKey(passphraseBytes(passphrase, true), salt);
    const { text, bytes } = serialize(state);
    const envelope = await encrypt(key, id, 0, salt, bytes);
    await access(copyKeys, ({ workouts }) => {
      if (workouts !== undefined) {
        throw new OfflineVaultError("exists", "There is already an offline workout vault on this browser.");
      }
      return { workouts: envelope, drafts: null };
    });
    return handle(key, envelope, text);
  }

  async function unlock(passphrase) {
    const { workouts: envelope } = await access();
    if (envelope === undefined) throw new OfflineVaultError("missing", "There is no offline workout vault on this browser.");
    checkEnvelope(envelope);
    const key = await deriveKey(passphraseBytes(passphrase, false), envelope.salt);
    return handle(key, envelope, await decrypt(key, envelope));
  }

  async function remove() {
    await access(copyKeys, () => ({ workouts: null, drafts: null }));
  }

  window.FitnessOfflineVault = { available, exists, create, unlock, remove };
})(window);
