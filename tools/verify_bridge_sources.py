#!/usr/bin/env python3
"""Verify sources for the Python distributions shipped in the prebuilt MCP bridge."""

import argparse
from contextlib import contextmanager, redirect_stdout
from email.parser import BytesParser
from hashlib import file_digest, sha256
from io import StringIO
from itertools import product
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tomllib
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

if __package__:
    from .audit_release import MCP_SITE, MCP_SOURCE, mcp_expected_files, read_member, safe_path, verify_mcp_image
    from .recover_debian_sources import release_inventory_checksums
else:
    from audit_release import MCP_SITE, MCP_SOURCE, mcp_expected_files, read_member, safe_path, verify_mcp_image
    from recover_debian_sources import release_inventory_checksums

NATIVE_PINS = Path(__file__).with_name('bridge-native-source-artifacts.json')
ADAPTER = 'fitness-log-mcp'
CRATES_REGISTRY = 'registry+https://github.com/rust-lang/crates.io-index'
MCP_ARCHITECTURES = {'linux/amd64': 'x86_64', 'linux/arm64': 'aarch64'}
FILENAME = r'[A-Za-z0-9][A-Za-z0-9+._~-]*'
MAX_METADATA = 2 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def check_directory(path):
    require(path.is_dir() and not path.is_symlink(), f'Missing or invalid source directory: {path}')


def check_file(path):
    require(path.is_file() and not path.is_symlink(), f'Missing or invalid regular file: {path}')


@contextmanager
def verified_file(path, expected, size=None):
    check_file(path)
    with path.open('rb') as raw:
        require((size is None or path.stat().st_size == size) and file_digest(raw, 'sha256').hexdigest() == expected,
                f'File does not match the recorded size and SHA-256: {path}')
        raw.seek(0)
        yield raw


def artifact(reference):
    url = urlsplit(reference['url'])
    filename = PurePosixPath(url.path).name
    checksum = reference['hash'].removeprefix('sha256:')
    require(url.scheme == 'https' and url.netloc == 'files.pythonhosted.org' and re.fullmatch(FILENAME, filename)
            and re.fullmatch(r'[a-f0-9]{64}', checksum) and reference['hash'].startswith('sha256:')
            and type(reference['size']) is int and reference['size'] > 0, 'Invalid PyPI artifact in archived MCP lock')
    return {'filename': filename, 'url': reference['url'], 'sha256': checksum, 'size': reference['size']}


def metadata_from_sdist(source, name, version):
    with tarfile.open(fileobj=source, mode='r:*') as archive:
        metadata = [member for member in archive.getmembers() if len(safe_path(member).parts) == 2
                    and safe_path(member).name == 'PKG-INFO']
        require(len(metadata) == 1 and metadata[0].isfile() and metadata[0].size <= MAX_METADATA,
                f'Invalid or ambiguous PKG-INFO in {name} source archive')
        headers = BytesParser().parsebytes(read_member(archive, metadata[0].name), headersonly=True)
        require(canonical(headers.get('Name', '')) == name and headers.get('Version') == version,
                f'Source archive metadata identifies a different distribution: {name}')
        cargo = metadata[0].name.rsplit('/', 1)[0] + '/Cargo.lock'
        if cargo in archive.getnames():
            raw_lock = read_member(archive, cargo)
            return {'member': cargo, 'sha256': sha256(raw_lock).hexdigest(),
                    'packages': {(row['name'], row['version']): row for row in tomllib.loads(raw_lock.decode())['package']}}


def wheel_tags(filename):
    _, python, abi, platform = filename.removesuffix('.whl').rsplit('-', 3)
    return {'-'.join(parts) for parts in product(python.split('.'), abi.split('.'), platform.split('.'))}


def installed_wheels(image, include_payload):
    metadata = {}
    payload = {}
    manifest, = json.loads(read_member(image, 'manifest.json'))
    for layer_name in manifest['Layers']:
        with tarfile.open(fileobj=image.extractfile(layer_name), mode='r|*') as layer:
            for member in layer:
                path = safe_path(member).as_posix()
                if not member.isfile() or not path.startswith(MCP_SITE):
                    continue
                path = path.removeprefix(MCP_SITE)
                if path.endswith('.dist-info/WHEEL') and path.count('/') == 1:
                    distribution = path.split('/', 1)[0].removesuffix('.dist-info')
                    name, version = distribution.rsplit('-', 1)
                    name = canonical(name)
                    require(name not in metadata and member.size <= MAX_METADATA, f'Repeated or oversized installed metadata: {path}')
                    with layer.extractfile(member) as data:
                        raw = data.read()
                    tags = set(re.findall(r'^Tag: (\S+)$', raw.decode(), re.MULTILINE))
                    require(tags, f'No compatibility tags in {path}')
                    metadata[name] = (version, tags)
                    if include_payload:
                        payload[path] = sha256(raw).hexdigest()
                elif include_payload:
                    require(path not in payload, f'Repeated installed wheel payload path: {path}')
                    with layer.extractfile(member) as data:
                        payload[path] = file_digest(data, 'sha256').hexdigest()
    return metadata, payload


def verify_wheel_payload(path, record, installed):
    with verified_file(path, record['sha256'], record['size']) as raw, ZipFile(raw) as wheel:
        checked = set()
        for member in wheel.infolist():
            parts = PurePosixPath(member.filename).parts
            require(parts and not member.filename.startswith('/') and '..' not in parts,
                    f'Unsafe path in wheel {path.name}: {member.filename}')
            if member.is_dir() or (len(parts) == 2 and parts[0].endswith('.dist-info') and parts[1] == 'RECORD'):
                # Installers regenerate RECORD for the installed environment.
                continue
            require(member.filename not in checked, f'Repeated file in wheel {path.name}: {member.filename}')
            checked.add(member.filename)
            with wheel.open(member) as payload:
                require(installed.get(member.filename) == file_digest(payload, 'sha256').hexdigest(),
                        f'Wheel payload differs from the image: {path.name}/{member.filename}')
        require(checked, f'No wheel payload files in {path.name}')
        return checked


def verify_image_wheels(image, inventory, lock, wheels):
    installed, payload = installed_wheels(image, wheels is not None)
    packages = {row['name']: row['version'] for row in inventory['python_packages']}
    require({name: row[0] for name, row in installed.items()} == packages, 'Installed WHEEL metadata differs from the image inventory')
    result = {}
    covered = set()
    for name in sorted(packages.keys() - {ADAPTER}):
        _, tags = installed[name]
        candidates = [artifact(item) for item in lock[name]['wheels']]
        matched = [item for item in candidates if wheel_tags(item['filename']) == tags]
        require(len(matched) == 1, f'Installed tags do not identify exactly one locked wheel: {name}')
        selected = matched[0]
        if wheels is not None:
            matched_payload = verify_wheel_payload(wheels / selected['filename'], selected, payload)
            selected['verified_payload_files'] = len(matched_payload)
            covered.update(matched_payload)
        result[name] = selected
    if wheels is not None:
        fragments = {f'{name.replace("-", "_")}-{version}.dist-info' for name, version in packages.items()}
        allowed_metadata = {f'{directory}/{name}' for directory in fragments for name in ('INSTALLER', 'RECORD', 'REQUESTED')}
        adapter_prefix = ('fitness_log_mcp/', f'fitness_log_mcp-{packages[ADAPTER]}.dist-info/') if ADAPTER in packages else ()
        unexpected = sorted(name for name in payload.keys() - covered - allowed_metadata if not name.startswith(adapter_prefix))
        require(not unexpected, f'Installed files are outside the verified wheels and installer records: {unexpected[:10]}')
    return result


def cargo_components(sbom):
    components = set()
    for component in sbom['components']:
        locator = component.get('purl', '')
        if not locator.startswith('pkg:cargo/'):
            continue
        package, separator, version = unquote(locator.split('?', 1)[0].split('#', 1)[0]).removeprefix('pkg:cargo/').rpartition('@')
        require(separator and re.fullmatch(FILENAME, package) and re.fullmatch(FILENAME, version),
                f'Invalid Cargo component in wheel SBOM: {locator}')
        components.add((package, version))
    return components


def verified_sboms(packet, inventories):
    evidence = packet / 'rust' / 'evidence' / 'wheels'
    check_directory(packet / 'rust')
    check_directory(evidence.parent)
    check_directory(evidence)
    result = []
    for inventory in inventories:
        platform = inventory['platform']
        architecture = platform.split('/')[1]
        check_directory(evidence / architecture)
        for package in inventory['python_packages']:
            name = package['name']
            if not package['sboms']:
                continue
            directory = evidence / architecture / name
            check_directory(directory)
            for filename, checksum in package['sboms'].items():
                require(re.fullmatch(FILENAME, filename), f'Invalid wheel SBOM filename: {filename}')
                with verified_file(directory / filename, checksum) as stream:
                    raw = stream.read(MAX_METADATA + 1)
                    require(len(raw) <= MAX_METADATA, f'Wheel SBOM exceeds the metadata size limit: {filename}')
                result.append({'wheel': name, 'platform': platform, 'sbom': filename, 'sbom_sha256': checksum,
                               'content': json.loads(raw)})
    return result


def verify_rust(packet, sboms, cargo):
    crate_dir = packet / 'rust' / 'crates'
    check_directory(crate_dir)
    crates = {}
    for sbom in sboms:
        name = sbom['wheel']
        components = cargo_components(sbom['content'])
        if not components:
            continue
        require(name in cargo, f'Wheel SBOM has Cargo components but its source archive has no Cargo.lock: {name}')
        for identity in sorted(components):
            locked = cargo[name]['packages'].get(identity)
            require(locked is not None, f'Wheel SBOM component missing from {name} Cargo.lock: {identity}')
            if 'source' not in locked:
                # Workspace code is staged with the wheel project's verified source distribution.
                continue
            require(locked['source'] == CRATES_REGISTRY and re.fullmatch(r'[a-f0-9]{64}', locked.get('checksum', '')),
                    f'Unhandled Cargo source for {identity} in {name}')
            record = crates.setdefault(identity, {'name': identity[0], 'version': identity[1],
                                                  'sha256': locked['checksum'], 'owners': []})
            require(record['sha256'] == locked['checksum'], f'Cargo.lock files disagree for {identity}')
            record['owners'].append({key: value for key, value in sbom.items() if key != 'content'})
    require(crates, 'No registry components found in the archived bridge wheel SBOMs')
    expected_names = set()
    for identity, record in sorted(crates.items()):
        filename = '{0}-{1}.crate'.format(*identity)
        expected_names.add(filename)
        with verified_file(crate_dir / filename, record['sha256']):
            record['filename'] = filename
            record['size'] = (crate_dir / filename).stat().st_size
    require({path.name for path in crate_dir.iterdir()} == expected_names, 'Unexpected archives in the Rust source directory')
    return [crates[key] for key in sorted(crates)]


def openssl_wheel_evidence(pins, sboms, platforms):
    component = pins['cryptography']
    source, = component['artifacts']
    evidence = []
    for record in sboms:
        if record['wheel'] != 'cryptography' or record['sbom'] != 'sbom.json':
            continue
        platform = record['platform']
        entries = record['content']['components']
        require(len(entries) == 1, f'Review native cryptography components for {platform}')
        embedded, = entries
        hashes = {field['alg']: field['content'] for field in embedded['hashes']}
        links = {ref['url'] for ref in embedded['externalReferences'] if ref['type'] == 'distribution'}
        options = {prop['name']: prop['value'] for prop in embedded['properties']}
        require(embedded['name'] == 'openssl' and embedded['version'] == component['version']
                and hashes.get('SHA-256') == source['sha256'] and links == {source['url']}
                and options.get('build:operating-system') == 'linux'
                and options.get('build:architecture') == MCP_ARCHITECTURES[platform] and options.get('build:flags'),
                f'OpenSSL source or build inputs do not match the wheel SBOM: {platform}')
        evidence.append({'platform': platform, 'sbom_sha256': record['sbom_sha256'], 'build_flags': options['build:flags']})
    require(len(evidence) == len(platforms) and {row['platform'] for row in evidence} == platforms,
            'Missing or repeated OpenSSL build evidence in the bridge SBOMs')
    return evidence


def verify_native(packet, versions, sboms, platforms):
    path = packet / 'native'
    check_directory(path)
    pins = json.loads(NATIVE_PINS.read_bytes())
    for project, component in pins.items():
        require(versions.get(project) == component['wheel_version'],
                f'Review native source pins for the installed {project} version')
        for reference in component['artifacts']:
            require(re.fullmatch(FILENAME, reference['filename']), f'Invalid native source filename for {project}')
            with verified_file(path / reference['filename'], reference['sha256'], reference['size']):
                pass
    pins['cryptography']['wheel_sboms'] = openssl_wheel_evidence(pins, sboms, platforms)
    return pins


def verify_bridge_sources(release, packet, wheels):
    check_directory(release)
    check_directory(packet)
    check_directory(packet / 'python')
    if wheels is not None:
        check_directory(wheels)
    checksums, manifest_hash = release_inventory_checksums(release / 'SHA256SUMS')
    source_name = 'fitness-log-source.tar.gz'
    with verified_file(release / source_name, checksums[source_name]) as source, tarfile.open(fileobj=source, mode='r:*') as archive:
        expected_image = mcp_expected_files(archive)
        revision = archive.pax_headers.get('comment')
        lock_bytes = read_member(archive, MCP_SOURCE + 'uv.lock')
        lock = {package['name']: package for package in tomllib.loads(lock_bytes.decode())['package']}
    image_records = []
    inventories = []
    for architecture in ('amd64', 'arm64'):
        inventory_name = f'mcp-packages.{architecture}.json'
        image_name = f'fitness-log-mcp-image-{architecture}.tar.gz'
        if inventory_name not in checksums and image_name not in checksums:
            continue
        with verified_file(release / inventory_name, checksums[inventory_name]) as raw:
            inventory = json.load(raw)
        with verified_file(release / image_name, checksums[image_name]) as raw, tarfile.open(fileobj=raw, mode='r:*') as image:
            with redirect_stdout(StringIO()):
                audited = verify_mcp_image(image, expected_image, revision)
            require(audited == inventory and inventory['platform'] == f'linux/{architecture}',
                    f'Bridge image, source and recorded inventory do not agree: {image_name}')
            selected = verify_image_wheels(image, inventory, lock, wheels)
        inventories.append(inventory)
        image_records.append({'platform': inventory['platform'], 'image_sha256': checksums[image_name],
                              'inventory_sha256': checksums[inventory_name], 'config_digest': inventory['image_config_digest'],
                              'wheels': selected})
    require(inventories, 'No bridge images in the audited release package')
    versions = {row['name']: row['version'] for row in inventories[0]['python_packages']}
    require(all({row['name']: row['version'] for row in item['python_packages']} == versions for item in inventories),
            'Bridge architectures disagree on locked Python versions')
    packages = []
    cargo = {}
    for name in sorted(versions.keys() - {ADAPTER}):
        selected = artifact(lock[name]['sdist'])
        with verified_file(packet / 'python' / selected['filename'], selected['sha256'], selected['size']) as sdist:
            cargo_lock = metadata_from_sdist(sdist, name, versions[name])
        record = {'name': name, 'version': versions[name], 'sdist': selected}
        if cargo_lock:
            cargo[name] = cargo_lock
            record['cargo_lock'] = {key: cargo_lock[key] for key in ('member', 'sha256')}
        packages.append(record)
    require({path.name for path in (packet / 'python').iterdir()} == {row['sdist']['filename'] for row in packages},
            'Unexpected Python source distribution files')
    sboms = verified_sboms(packet, inventories)
    platforms = {item['platform'] for item in inventories}
    return {'format': 1, 'release_revision': revision, 'release_manifest_sha256': manifest_hash,
            'project_source_sha256': checksums[source_name], 'uv_lock_sha256': sha256(lock_bytes).hexdigest(),
            'adapter': {'name': ADAPTER, 'version': versions[ADAPTER], 'in_source': MCP_SOURCE},
            'images': image_records, 'python_packages': packages,
            'native_components': verify_native(packet, versions, sboms, platforms),
            'rust_components': verify_rust(packet, sboms, cargo)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True, help='Audited release package directory.')
    parser.add_argument('--packet', type=Path, required=True, help='Staged bridge-only source packet directory.')
    parser.add_argument('--wheel-evidence', type=Path, help='Optional directory of original binary wheels to compare with both images.')
    args = parser.parse_args(argv)
    try:
        report = verify_bridge_sources(args.release, args.packet, args.wheel_evidence)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, tarfile.TarError, BadZipFile) as error:
        parser.exit(1, f'Bridge source verification failed: {error}\n')


if __name__ == '__main__':
    main()
