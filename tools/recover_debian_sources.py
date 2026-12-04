#!/usr/bin/env python3
"""Recover and verify signed Debian source packages for release image inventories."""

import argparse
from hashlib import file_digest, sha1, sha256
import json
import lzma
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote
from urllib.request import urlopen

if __package__:
    from .audit_release import DEBIAN_NAME, DEBIAN_VERSION
else:
    from audit_release import DEBIAN_NAME, DEBIAN_VERSION

SNAPSHOT = 'https://snapshot.debian.org'
FINGERPRINT = r'(?:[0-9A-F]{40}|[0-9A-F]{64})'
SHA1 = r'[a-f0-9]{40}'
SHA256 = r'[a-f0-9]{64}'
FILENAME = r'[A-Za-z0-9][A-Za-z0-9+._~-]*'
MAX_METADATA = 2 * 1024 * 1024
SOURCE_INDEX = 'main/source/Sources.xz'
INDEX_PATH = r'[a-zA-Z0-9][a-zA-Z0-9+._~/-]*'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def valid_source(name, version):
    return matches(DEBIAN_NAME, name) and matches(DEBIAN_VERSION, version)


def make_plan(inventories, only, *, release_checksums=None):
    images = []
    sources = set()
    for inventory in inventories:
        raw = read_metadata(inventory) if release_checksums is not None else inventory.read_bytes()
        inventory_sha256 = sha256(raw).hexdigest()
        if release_checksums is not None:
            require(release_checksums.get(inventory.name) == inventory_sha256,
                    f'Image inventory does not match the release checksums: {inventory}')
        data = json.loads(raw)
        require(data['version'] == 1 and data['platform'] in ('linux/amd64', 'linux/arm64')
                and matches(r'[a-f0-9]{40}|[a-f0-9]{64}', data['revision'])
                and matches(f'sha256:{SHA256}', data['image_config_digest'])
                and matches(SHA256, data['dpkg_status_sha256']), f'Invalid image inventory: {inventory}')
        rows = [(row['package'], row['version']) for row in data['source_packages']]
        installed = {(row['source'], row['source_version']) for row in data['binary_packages']}
        require(rows and all(valid_source(*entry) for entry in rows)
                and len(set(rows)) == len(rows) and set(rows) == installed,
                f'Source list does not match installed packages: {inventory}')
        images.append({key: data[key] for key in ('platform', 'revision', 'image_config_digest', 'dpkg_status_sha256')}
                      | {'inventory_sha256': inventory_sha256})
        sources.update(rows)
    require(len({image['image_config_digest'] for image in images}) == len(images), 'Duplicate image inventory')
    if release_checksums is not None:
        require(len({image['revision'] for image in images}) == 1, 'Image inventories must match the same release revision')
    if only:
        selected = {tuple(value.split('=', 1)) for value in only}
        require(selected <= sources, 'Every selection must be an exact package=version from an input inventory')
        sources = selected
    return {'images': sorted(images, key=lambda row: row['image_config_digest']),
            'sources': [{'package': name, 'version': version} for name, version in sorted(sources)]}


def read_metadata(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_METADATA,
            f'Missing or invalid metadata file: {path.name}')
    with path.open('rb') as metadata:
        raw = metadata.read(MAX_METADATA + 1)
    require(len(raw) <= MAX_METADATA, f'Metadata file exceeds the maximum size: {path.name}')
    return raw


def verify_signature(path, keyring, homedir, *, raw=None):
    input_path = str(path) if raw is None else '-'
    result = subprocess.run(
        ['gpgv', '--homedir', str(homedir), '--keyring', str(keyring), '--output', '-', '--status-fd', '2',
         '--', input_path], input=raw, capture_output=True, timeout=30, check=False,
    )
    statuses = result.stderr.decode(errors='replace').splitlines()
    valid_signatures = [line.split()[2:] for line in statuses if line.startswith('[GNUPG:] VALIDSIG ')]
    fingerprints = sorted({fields[0] for fields in valid_signatures if fields and matches(FINGERPRINT, fields[0])})
    require(result.returncode == 0 and fingerprints, f'Debian signature verification failed: {path.name}')
    return fingerprints, result.stdout.decode()


def control_fields(lines, filename):
    fields = {}
    field = None
    for line in lines:
        if line.startswith((' ', '\t')):
            require(field is not None, f'Invalid continuation: {filename}')
            fields[field].append(line.strip())
        else:
            name, colon, value = line.partition(':')
            field = name.casefold()
            require(colon and matches(r'[a-z0-9-]+', field) and field not in fields,
                    f'Invalid or repeated descriptor field: {filename}')
            fields[field] = [value.strip()]
    return fields


def descriptor_parts(lines, package, version, path):
    fields = control_fields(lines, path.name)
    require(fields.get('source') == [package] and fields.get('version') == [version],
            f'Signed descriptor describes another package or version: {path.name}')
    parts = {}
    for field, checksum_pattern in (('checksums-sha256', SHA256), ('checksums-sha1', SHA1), ('files', r'[a-f0-9]{32}')):
        checksums = {}
        lines = fields.get(field, [])
        require(len(lines) > 1 and not lines[0], f'Missing or invalid {field}: {path.name}')
        for line in lines[1:]:
            row = line.split()
            require(len(row) == 3, f'Invalid checksum row: {path.name}')
            value, size, name = row
            require(matches(checksum_pattern, value) and matches(r'[0-9]{1,14}', size)
                    and matches(FILENAME, name) and name not in checksums and name != path.name,
                    f'Invalid or repeated source part: {path.name}')
            checksums[name] = (int(size), value)
        parts[field] = checksums
    strong = parts['checksums-sha256']
    weak = parts['checksums-sha1']
    require(all({name: row[0] for name, row in records.items()} == {name: row[0] for name, row in strong.items()}
                for records in parts.values()), f'Descriptor file lists disagree: {path.name}')
    return {name: {'size': size, 'sha256': digest, 'sha1': weak[name][1]}
            for name, (size, digest) in sorted(strong.items())}


def signed_descriptor(path, package, version, keyring, homedir):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_METADATA,
            f'Missing or invalid descriptor: {path.name}')
    fingerprints, text = verify_signature(path, keyring, homedir)
    return fingerprints, descriptor_parts(text.rstrip('\r\n').splitlines(), package, version, path)


def snapshot_json(endpoint):
    with urlopen(f'{SNAPSHOT}{endpoint}', timeout=20) as response:
        raw = response.read(MAX_METADATA + 1)
    require(len(raw) <= MAX_METADATA, 'Debian Snapshot metadata exceeds the maximum size')
    return json.loads(raw)


def descriptor_name(package, version):
    return f'{package}_{version.split(":", 1)[-1]}.dsc'


def valid_origin(row):
    return (matches(FILENAME, row['name']) and matches(SHA1, row['sha1'])
            and type(row['size']) is int and row['size'] >= 0
            and matches(r'[a-z]+(?:-[a-z]+)*', row['archive'])
            and matches(r'[0-9]{8}T[0-9]{6}Z', row['first_seen'])
            and matches(r'/pool(?:-[a-z]+)?/[a-zA-Z0-9+._~/-]+', row['pool_path'])
            and all(part not in ('', '.', '..') for part in row['pool_path'][1:].split('/')))


def candidates(package, version):
    data = snapshot_json(f'/mr/package/{quote(package, safe="")}/{quote(version, safe="")}/srcfiles')
    require(data['package'] == package and data['version'] == version, 'Unexpected Debian Snapshot source identity')
    records = {}
    for digest in sorted({item['hash'] for item in data['result']}):
        require(matches(SHA1, digest), 'Invalid Debian Snapshot file address')
        evidence = snapshot_json(f'/mr/file/{digest}/info')
        require(evidence['hash'] == digest, 'Unexpected Debian Snapshot file address')
        for item in evidence['result']:
            row = {'name': item['name'], 'sha1': digest, 'size': item['size'], 'archive': item['archive_name'],
                   'first_seen': item['first_seen'], 'pool_path': item['path']}
            if valid_origin(row):
                records.setdefault(row['name'], {}).setdefault(digest, row)
    return records


def download(row, destination, signed_checksum=None):
    address, checksum = sha1(), sha256()
    with urlopen(f'{SNAPSHOT}/file/{row["sha1"]}', timeout=20) as response, destination.open('xb') as output:
        remaining = row['size']
        while remaining:
            chunk = response.read(min(1024 * 1024, remaining))
            require(chunk, f'Incomplete Debian Snapshot file: {destination.name}')
            output.write(chunk)
            address.update(chunk)
            checksum.update(chunk)
            remaining -= len(chunk)
        require(not response.read(1), f'Oversized Debian Snapshot file: {destination.name}')
    require(address.hexdigest() == row['sha1'], f'Debian Snapshot file address mismatch: {destination.name}')
    require(signed_checksum is None or checksum.hexdigest() == signed_checksum, f'SHA-256 mismatch: {destination.name}')
    return row | {'sha256': checksum.hexdigest()}


def package_directory(root, package, version):
    return root / 'sources' / f'pkg-{package}' / quote(version, safe='')


def recover_package(root, keyring, homedir, package, version):
    directory = package_directory(root, package, version)
    directory.mkdir(parents=True)
    records = candidates(package, version)
    name = descriptor_name(package, version)
    descriptor = records.get(name, {})
    require(len(descriptor) == 1, f'Missing or ambiguous Debian Snapshot descriptor: {name}')
    dsc = next(iter(descriptor.values()))
    require(dsc['size'] <= MAX_METADATA, f'Descriptor exceeds the maximum size: {name}')
    files = [download(dsc, directory / name)]
    fingerprints, parts = signed_descriptor(directory / name, package, version, keyring, homedir)
    for part, expected in parts.items():
        row = records.get(part, {}).get(expected['sha1'])
        require(row and row['size'] == expected['size'], f'Signed file missing from Debian Snapshot: {part}')
        files.append(download(row, directory / part, expected['sha256']))
    return {'package': package, 'version': version, 'fingerprints': fingerprints, 'files': files}


def plain_directory(directory):
    require(directory.is_dir() and not directory.is_symlink(), f'Missing or invalid directory: {directory}')


def verify_source_directories(root, plan):
    plain_directory(root / 'sources')
    package_dirs = {}
    for source in plan['sources']:
        directory = package_directory(root, **source)
        package_dirs.setdefault(directory.parent, set()).add(directory.name)
    require(set((root / 'sources').iterdir()) == set(package_dirs), 'Unexpected packet source directories')
    for directory, versions in package_dirs.items():
        plain_directory(directory)
        require({path.name for path in directory.iterdir()} == versions, 'Unexpected packet source versions')


def verify_packet(root, plan, keyring, homedir):
    plain_directory(root)
    plain_directory(root / 'sources')
    require({path.name for path in root.iterdir()} == {'manifest.json', 'sources'}, 'Unexpected packet contents')
    manifest_path = root / 'manifest.json'
    require(manifest_path.is_file() and not manifest_path.is_symlink(), 'Missing or invalid packet manifest')
    manifest = json.loads(manifest_path.read_bytes())
    require(manifest['format'] == 1 and manifest['plan'] == plan, 'Packet does not match the selected image inventories')
    require([{key: row[key] for key in ('package', 'version')} for row in manifest['packages']] == plan['sources'],
            'Packet source list does not match the plan')
    verify_source_directories(root, plan)
    for entry in manifest['packages']:
        package, version = entry['package'], entry['version']
        directory = package_directory(root, package, version)
        plain_directory(directory)
        dsc = descriptor_name(package, version)
        fingerprints, parts = signed_descriptor(directory / dsc, package, version, keyring, homedir)
        require(entry['fingerprints'] == fingerprints, f'Descriptor signature changed: {dsc}')
        records = {row['name']: row for row in entry['files']}
        require(len(records) == len(entry['files']) and set(records) == {dsc, *parts}
                and set(records) == {path.name for path in directory.iterdir()}, f'Incomplete or unexpected files: {dsc}')
        for name, row in records.items():
            require(valid_origin(row) and matches(SHA256, row['sha256']), f'Invalid provenance record: {name}')
            path = directory / name
            require(path.is_file() and not path.is_symlink() and path.stat().st_size == row['size'],
                    f'Missing, invalid or wrong-sized file: {name}')
            if name in parts:
                require(all(row[key] == value for key, value in parts[name].items()),
                        f'Provenance differs from the signed descriptor: {name}')
            for algorithm in ('sha1', 'sha256'):
                with path.open('rb') as contents:
                    require(file_digest(contents, algorithm).hexdigest() == row[algorithm],
                            f'{algorithm.upper()} mismatch: {name}')


def release_inventory_checksums(path):
    raw = read_metadata(path)
    checksums = {}
    for line in raw.decode().splitlines():
        row = line.split()
        require(len(row) == 2, 'Invalid release checksum manifest row')
        digest, filename = row
        filename = filename.removeprefix('*')
        require(matches(SHA256, digest) and matches(FILENAME, filename) and filename not in checksums,
                'Invalid or repeated release checksum manifest entry')
        checksums[filename] = digest
    require(checksums, 'Empty release checksum manifest')
    return checksums, sha256(raw).hexdigest()


def archive_file_hashes(rows, label, *, name_pattern=FILENAME):
    require(len(rows) > 1 and not rows[0], f'Missing or invalid SHA-256 list: {label}')
    files = {}
    for line in rows[1:]:
        row = line.split()
        require(len(row) == 3, f'Invalid SHA-256 row: {label}')
        digest, size, name = row
        require(matches(SHA256, digest) and matches(r'[0-9]{1,14}', size) and matches(name_pattern, name)
                and name not in files and all(part not in ('', '.', '..') for part in name.split('/')),
                f'Invalid or repeated SHA-256 record: {label}')
        files[name] = {'sha256': digest, 'size': int(size)}
    return files


def verify_archive_file(path, expected, *, copy=None):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size == expected['size'],
            f'Missing, invalid or wrong-sized archive file: {path}')
    with path.open('rb') as contents:
        if copy is None:
            digest = file_digest(contents, 'sha256')
        else:
            digest = sha256()
            remaining = expected['size']
            while remaining:
                chunk = contents.read(min(1024 * 1024, remaining))
                require(chunk, f'Truncated archive file: {path}')
                digest.update(chunk)
                copy.write(chunk)
                remaining -= len(chunk)
            require(not contents.read(1), f'Oversized archive file: {path}')
        require(digest.hexdigest() == expected['sha256'], f'SHA-256 mismatch: {path}')


def source_index_entries(index, expected, homedir):
    with tempfile.TemporaryFile(dir=homedir) as verified:
        verify_archive_file(index, expected, copy=verified)
        verified.seek(0)
        yield from read_source_index(verified, index.name)


def read_source_index(verified, label):
    with lzma.open(verified, 'rt', encoding='utf-8') as stream:
        stanza = []
        for line in stream:
            if line.strip():
                stanza.append(line.rstrip('\r\n'))
            elif stanza:
                yield control_fields(stanza, label)
                stanza = []
        if stanza:
            yield control_fields(stanza, label)


def verify_archive_packet(root, plan, archives, keyring, homedir):
    plain_directory(root)
    verify_source_directories(root, plan)
    required = {(row['package'], row['version']) for row in plan['sources']}
    releases = []
    sources = {}
    for codename, release, index in archives:
        require(matches(r'[a-z0-9][a-z0-9-]*', codename), 'Invalid Debian archive codename')
        raw = read_metadata(release)
        fingerprints, signed = verify_signature(release, keyring, homedir, raw=raw)
        header = control_fields(signed.rstrip('\r\n').splitlines(), release.name)
        require(header.get('origin') == ['Debian'] and header.get('codename') == [codename] and len(header.get('date', [])) == 1,
                f'Unexpected signed Debian Release identity: {codename}')
        expected = archive_file_hashes(header.get('sha256', []), release.name, name_pattern=INDEX_PATH).get(SOURCE_INDEX)
        require(expected is not None, f'Signed Release has no {SOURCE_INDEX}: {codename}')
        release_hash = sha256(raw).hexdigest()
        require(all(entry['inrelease_sha256'] != release_hash for entry in releases), 'Repeated signed Debian Release')
        releases.append({'codename': codename, 'inrelease_sha256': release_hash, 'signers': fingerprints,
                         'date': header['date'][0], 'valid_until': header.get('valid-until', [None])[0],
                         'index_path': SOURCE_INDEX, 'index': expected})
        present = set()
        for stanza in source_index_entries(index, expected, homedir):
            identity = (stanza.get('package', [''])[0], stanza.get('version', [''])[0])
            if identity not in required:
                continue
            require(stanza['package'] == [identity[0]] and stanza['version'] == [identity[1]],
                    f'Invalid source identity in {codename}: {"=".join(identity)}')
            require(identity not in present, f'Repeated source version in {codename}: {"=".join(identity)}')
            present.add(identity)
            pool = stanza.get('directory', [''])[0]
            require(stanza.get('directory') == [pool] and matches(r'pool/[a-zA-Z0-9+._~/-]+', pool)
                    and all(part not in ('', '.', '..') for part in pool.split('/')), f'Invalid signed pool path: {pool}')
            files = archive_file_hashes(stanza.get('checksums-sha256', []), '='.join(identity))
            record = sources.setdefault(identity, {'package': identity[0], 'version': identity[1], 'files': files, 'archives': []})
            require(files == record['files'], f'Signed archive indexes disagree for {"=".join(identity)}')
            record['archives'].append({'codename': codename, 'inrelease_sha256': release_hash, 'pool_directory': pool})
    if missing := required - sources.keys():
        raise ValueError(f'Signed archive indexes omit planned sources: {", ".join("=".join(identity) for identity in sorted(missing))}')

    records = []
    for package, version in sorted(required):
        record = sources[package, version]
        records.append(record)
        directory = package_directory(root, package, version)
        plain_directory(directory)
        descriptor = directory / descriptor_name(package, version)
        files = record['files']
        require({path.name for path in directory.iterdir()} == files.keys() and descriptor.name in files
                and {name for name in files if name.endswith('.dsc')} == {descriptor.name},
                f'Incomplete or unexpected archive source files: {descriptor.name}')
        for name, part in files.items():
            if name != descriptor.name:
                verify_archive_file(directory / name, part)
        raw = read_metadata(descriptor)
        expected = files[descriptor.name]
        require(len(raw) == expected['size'] and sha256(raw).hexdigest() == expected['sha256'],
                f'SHA-256 mismatch: {descriptor}')
        raw = raw.decode().replace('\r\n', '\n')
        require(raw.startswith('-----BEGIN PGP SIGNED MESSAGE-----\n') and '\n\n' in raw
                and '\n-----BEGIN PGP SIGNATURE-----' in raw, f'Invalid clearsigned descriptor format: {descriptor.name}')
        text = raw.split('\n\n', 1)[1].split('\n-----BEGIN PGP SIGNATURE-----', 1)[0]
        parts = descriptor_parts([line.removeprefix('- ') for line in text.rstrip('\n').splitlines()], package, version, descriptor)
        require({name: {key: row[key] for key in ('sha256', 'size')} for name, row in parts.items()}
                == {name: row for name, row in files.items() if name != descriptor.name},
                f'Archive source index and descriptor disagree: {descriptor.name}')
    return {'format': 1, 'plan': plan, 'archives': releases, 'sources': records}


def recover(root, plan, keyring, homedir):
    root.mkdir(mode=0o700)
    try:
        entries = [recover_package(root, keyring, homedir, **source) for source in plan['sources']]
        manifest = {'format': 1, 'plan': plan, 'packages': entries}
        with (root / 'manifest.json').open('x') as output:
            output.write(json.dumps(manifest, indent=2) + '\n')
        verify_packet(root, plan, keyring, homedir)
    except BaseException:
        shutil.rmtree(root)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('plan', 'recover', 'verify', 'verify-archive'):
        command = commands.add_parser(name)
        command.add_argument('--inventory', type=Path, action='append', required=True,
                             help='An audited debian-packages JSON file. Repeat for each image.')
        selection = command.add_mutually_exclusive_group(required=name == 'recover')
        selection.add_argument('--only', action='append', help='Exact package=version. Repeat for a small packet.')
        if name == 'recover':
            selection.add_argument('--all', action='store_true', help='Download every source in the plan.')
        if name != 'plan':
            command.add_argument('--keyring', type=Path, required=True, help='Trusted Debian OpenPGP keyring.')
            command.add_argument('directory', type=Path, help='Local packet directory. Recovery creates a new directory.')
        if name == 'verify-archive':
            command.add_argument('--release-checksums', type=Path, required=True, help='The audited release SHA256SUMS file.')
            command.add_argument('--archive', nargs=3, action='append', required=True, metavar=('CODENAME', 'INRELEASE', 'SOURCES_XZ'),
                                 help='Local signed Debian InRelease and main/source/Sources.xz. Repeat for each archive.')
            command.add_argument('--json', action='store_true', help='Print verified source and archive provenance as JSON.')
    args = parser.parse_args(argv)
    try:
        checksums, release_digest = (release_inventory_checksums(args.release_checksums)
                                     if args.command == 'verify-archive' else (None, None))
        plan = make_plan(args.inventory, args.only, release_checksums=checksums)
        if args.command == 'plan':
            print(json.dumps(plan, indent=2))
            return 0
        keyring = args.keyring.resolve(strict=True)
        require(keyring.is_file(), 'The trusted Debian keyring must be a file')
        with tempfile.TemporaryDirectory(prefix='fitness-debian-gpgv-') as home:
            if args.command == 'recover':
                recover(args.directory, plan, keyring, Path(home))
            elif args.command == 'verify-archive':
                archives = [(codename, Path(release), Path(index)) for codename, release, index in args.archive]
                archive_keyring = Path(home) / 'archive.gpg'
                shutil.copyfile(keyring, archive_keyring)
                result = verify_archive_packet(args.directory, plan, archives, archive_keyring, Path(home))
                if args.json:
                    with archive_keyring.open('rb') as keyring_file:
                        result['archive_keyring_sha256'] = file_digest(keyring_file, 'sha256').hexdigest()
                    result['release_checksums_sha256'] = release_digest
            else:
                verify_packet(args.directory, plan, keyring, Path(home))
        if args.command == 'verify-archive' and args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f'Verified {len(plan["sources"])} Debian source packages for {len(plan["images"])} image inventories.')
    except (OSError, ValueError, KeyError, TypeError, EOFError, lzma.LZMAError, subprocess.SubprocessError) as error:
        parser.exit(1, f'{error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
