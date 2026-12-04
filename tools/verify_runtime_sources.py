#!/usr/bin/env python3
"""Verify the shared and app-only upstream source packet against prebuilt images."""

import argparse
import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import zipfile

if __package__:
    from .audit_release import IMAGE_REVISION_LABEL, mcp_image_tag, read_member, safe_path
else:
    from audit_release import IMAGE_REVISION_LABEL, mcp_image_tag, read_member, safe_path


PYTHON_VERSION = '3.13.18'
PYTHON_ARCHIVE = f'Python-{PYTHON_VERSION}.tar.xz'
PYTHON_IMAGE = (f'python:{PYTHON_VERSION}-slim-bookworm'
                '@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3')
PYTHON_KEY = '7169605F62C751356D054A26A821E680E5FA6305'
IANA_VERSION = '2026f'
IANA_KEY = '7E3792A9D8ACF7D633BC1588ED97E90E62AA7E34'
RUNTIME_LIB = f'usr/local/lib/python{PYTHON_VERSION.rsplit(".", 1)[0]}/'
SITE = 'site-packages/'
VIEWER = 'app/animations/viewer.js'
VIEWER_NOTICE = 'app/animations/THIRD_PARTY_NOTICES.txt'
# The Docker Official Image deletes test directories after running ensurepip.
PIP_REMOVED_TESTS = {'pip/_vendor/certifi/tests/__init__.py', 'pip/_vendor/certifi/tests/test_certify.py'}
PACKAGES = {'pip': ('26.2.2', 'src/pip', 'py3-none-any'),
            'gunicorn': ('27.0.1', 'gunicorn', 'py3-none-any'),
            'tzdata': ('2026.6', 'src/tzdata', 'py2.py3-none-any')}

# Python's release recipe, PyPI release files, and the IANA release archives.
SHA256 = {
    'docker-python-3.13.18.Dockerfile': '70be02ef4e0ddfaa03548e710c5c0ee4d3295b08f813cbe165cdd8b07bb690c5',
    PYTHON_ARCHIVE: 'abb0102e6d4ae027509bcb82327d9dd85515b44a3ba8ad538cfc5e9847029f68',
    'pip-26.2.2.tar.gz': '3a8e5c800492787f33a4114ef54444546c340df428974ebba17e0fd47e11af2f',
    'pip-26.2.2-py3-none-any.whl': 'fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70',
    'gunicorn-27.0.1.tar.gz': 'b1514965361c8b7e8107a80aa2a92636878df1ccfac6dd204a676426e04d9e3e',
    'gunicorn-27.0.1-py3-none-any.whl': '378b26b9a38adcf4592f28828233c1716acc55e833ea06bf48719782efaa0d10',
    'tzdata-2026.6.tar.gz': '85d2cd9c09f81f0bb29db27759fc83af4f1e620efb814f8c5bf8b4cc4feece6d',
    'tzdata-2026.6-py2.py3-none-any.whl': '0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec',
    'tzdata-2026.6-update.py': 'd0cee1c1e28528b565219ab6a876fab155de89e950041de82c69a434d4efda18',
    f'tzdata{IANA_VERSION}.tar.gz': '01b4a91cec5167ed48c11e8ab78f2048cead78ce94b0cafcad0ae8c5a3044d3d',
    f'tzcode{IANA_VERSION}.tar.gz': '5a18da01393679ef2559214dc687563f7f3d05691f6f58b7fbc0166f3e796cd6',
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path, scheme='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, scheme)


def release_files(root):
    files = {}
    for row in (root / 'SHA256SUMS').read_text(encoding='ascii').splitlines():
        match = re.fullmatch(r'([a-f0-9]{64})  ([a-z0-9_.-]+)', row)
        check(match is not None, 'Invalid release checksum record')
        digest, name = match.groups()
        check(name not in files and file_hash(root / name).hexdigest() == digest,
              f'Duplicate or changed release file {name}')
        files[name] = digest
    return files


def verify_signatures(packet):
    signed = {PYTHON_KEY: ('python-release-key.asc', (PYTHON_ARCHIVE,)),
              IANA_KEY: ('iana-release-key.asc', (f'tzdata{IANA_VERSION}.tar.gz', f'tzcode{IANA_VERSION}.tar.gz'))}
    with tempfile.TemporaryDirectory(prefix='fitness-runtime-signer-') as gpg_home:
        for fingerprint, (key, archives) in signed.items():
            keyring = Path(gpg_home) / f'{fingerprint}.gpg'
            subprocess.run(['gpg', '--no-options', '--homedir', gpg_home, '--batch', '--output', keyring,
                            '--dearmor', packet / key], capture_output=True, check=True)
            for archive in archives:
                result = subprocess.run(['gpgv', '--homedir', gpg_home, '--keyring', keyring, '--status-fd', '1',
                                         packet / (archive + '.asc'), packet / archive],
                                        capture_output=True, text=True, check=True)
                valid = [line.split() for line in result.stdout.splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
                check(len(valid) == 1 and fingerprint in {valid[0][2], valid[0][-1]},
                      f'Unexpected signing key for {archive}')


def tar_file_hashes(archive, prefix):
    files = {}
    for member in archive:
        name = safe_path(member).as_posix()
        if not name.startswith(prefix) or member.isdir():
            continue
        check(member.isfile() and name not in files, f'Nonregular or duplicate source entry {name}')
        files[name] = sha256(archive.extractfile(member).read())
    return {name.removeprefix(prefix): digest for name, digest in files.items()}


def package_payload(packet, name):
    version, source_path, wheel_tag = PACKAGES[name]
    wheel_name = f'{name}-{version}-{wheel_tag}.whl'
    prefix = f'{name}/'
    with tarfile.open(packet / f'{name}-{version}.tar.gz') as source:
        source_files = tar_file_hashes(source, f'{name}-{version}/{source_path}/')
    with zipfile.ZipFile(packet / wheel_name) as wheel:
        members = [member for member in wheel.namelist() if not member.endswith('/')]
        check(len(members) == len(set(members)), f'Duplicate wheel entry in {wheel_name}')
        installed = {member: sha256(wheel.read(member)) for member in members if not member.endswith('/RECORD')}
    payload = {member.removeprefix(prefix): digest for member, digest in installed.items()
               if member.startswith(prefix)}
    check(payload and payload == source_files, f'Wheel and source package differ for {name}')
    return wheel_name, installed, len(payload)


def verify_upstream(packet, source):
    for name, digest in SHA256.items():
        check(file_hash(packet / name).hexdigest() == digest, f'Unexpected upstream digest for {name}')
    verify_signatures(packet)
    pins = (f'ENV GPG_KEY {PYTHON_KEY}', f'ENV PYTHON_VERSION {PYTHON_VERSION}',
            f'ENV PYTHON_SHA256 {SHA256[PYTHON_ARCHIVE]}')
    recipe = (packet / f'docker-python-{PYTHON_VERSION}.Dockerfile').read_text().splitlines()
    check(all(pin in recipe for pin in pins) and '\t\t--with-ensurepip \\' in recipe,
          'Docker Official Image recipe does not contain the reviewed Python inputs')
    for name in ('Dockerfile', 'clients/mcp/Dockerfile'):
        dockerfile = read_member(source, name).decode().splitlines()
        bases = [line.split()[1] for line in dockerfile if line.startswith('FROM python:')]
        check(bases and set(bases) == {PYTHON_IMAGE}, f'Python base has changed in {name}')

    packages = {name: package_payload(packet, name) for name in PACKAGES}
    requirements = read_member(source, 'requirements.txt').decode().splitlines()
    for name in ('gunicorn', 'tzdata'):
        check(f'{name}=={PACKAGES[name][0]} --hash=sha256:{SHA256[packages[name][0]]}' in requirements,
              f'App wheel pin has changed for {name}')
    with tarfile.open(packet / PYTHON_ARCHIVE) as cpython:
        stdlib = tar_file_hashes(cpython, f'Python-{PYTHON_VERSION}/Lib/')
        stdlib['LICENSE.txt'] = sha256(read_member(cpython, f'Python-{PYTHON_VERSION}/LICENSE'))
    check(stdlib.get(f'ensurepip/_bundled/{packages["pip"][0]}') == SHA256[packages['pip'][0]],
          'The CPython ensurepip wheel differs from the PyPI wheel')
    with zipfile.ZipFile(packet / packages['tzdata'][0]) as wheel:
        check(f'IANA_VERSION = "{IANA_VERSION}"' in wheel.read('tzdata/__init__.py').decode().splitlines(),
              'Python time zone package declares a different IANA release')
    with tarfile.open(packet / f'tzcode{IANA_VERSION}.tar.gz') as archive:
        check(read_member(archive, 'version').decode().strip() == IANA_VERSION, 'Wrong IANA source version')

    three_lock = json.loads(read_member(source, 'tools/motion/package-lock.json'))['packages']['node_modules/three']
    three = packet / f'three-{three_lock["version"]}.tgz'
    integrity = base64.b64encode(file_hash(three, 'sha512').digest()).decode('ascii')
    check(three_lock['integrity'] == f'sha512-{integrity}', 'Three.js archive differs from the viewer lock')
    with tarfile.open(three) as upstream:
        notice = f'Three.js {three_lock["version"]}\n\n'.encode() + read_member(upstream, 'package/LICENSE')
        check(notice == read_member(source, VIEWER_NOTICE), 'Bundled Three.js notice differs from the upstream license')
    return packages, stdlib


def verify_image(package_root, release, revision, architecture, bridge, stdlib, installed, viewer):
    service = '-mcp' if bridge else ''
    name = f'fitness-log{service}-image-{architecture}.tar.gz'
    inventory = f'{"mcp" if bridge else "debian"}-packages.{architecture}.json'
    check({name, inventory} <= release.keys(), f'Missing release checksum for {name} or its inventory')
    report = json.loads((package_root / inventory).read_bytes())
    found = set()
    observed_stdlib = set()
    with tarfile.open(package_root / name) as archive:
        layers = json.loads(read_member(archive, 'manifest.json'))
        check(len(layers) == 1, f'Expected one platform in {name}')
        manifest = layers[0]
        raw = read_member(archive, manifest['Config'])
        digest = sha256(raw)
        config = json.loads(raw)
        platform = f'linux/{architecture}'
        tag = mcp_image_tag(revision, platform) if bridge else f'fitness-log-local:{revision[:12]}-{architecture}'
        settings = config['config']
        check(report['platform'] == platform == f'{config["os"]}/{config["architecture"]}'
              and report['revision'] == settings['Labels'][IMAGE_REVISION_LABEL] == revision
              and report['image_config_digest'] == f'sha256:{digest}'
              and manifest['Config'] == f'blobs/sha256/{digest}' and manifest['RepoTags'] == [tag],
              f'Image identity differs from its release inventory for {name}')
        env = set(settings['Env'])
        check({f'GPG_KEY={PYTHON_KEY}', f'PYTHON_VERSION={PYTHON_VERSION}',
               f'PYTHON_SHA256={SHA256[PYTHON_ARCHIVE]}'} <= env, f'Unexpected shared Python build in {name}')

        expected = {RUNTIME_LIB + SITE + entry: value for entry, value in installed.items()}
        if not bridge:
            expected.update(viewer)
        for layer_name in manifest['Layers']:
            with tarfile.open(fileobj=archive.extractfile(layer_name), mode='r|*') as layer:
                for member in layer:
                    path = safe_path(member)
                    entry = path.as_posix()
                    if path.name.startswith('.wh.'):
                        target = path.parent if path.name == '.wh..wh..opq' else path.with_name(path.name[4:])
                        monitored = (RUNTIME_LIB.rstrip('/'), *viewer)
                        check(not any(target == location or target in location.parents or location in target.parents
                                      for location in map(PurePosixPath, monitored)),
                              f'Whiteout in audited runtime at {entry}')
                    if entry in expected:
                        check(entry not in found and member.isfile(), f'Unexpected image entry at {entry}')
                        actual = sha256(layer.extractfile(member).read())
                        check(actual == expected[entry], f'Wheel or viewer file differs at {entry} in {name}')
                        found.add(entry)
                    if not entry.startswith(RUNTIME_LIB) or member.isdir():
                        continue
                    relative = entry.removeprefix(RUNTIME_LIB)
                    if relative.startswith((SITE, 'lib-dynload/', 'config-')) or relative.startswith('_sysconfigdata_'):
                        continue
                    check(relative in stdlib and relative not in observed_stdlib and member.isfile()
                          and sha256(layer.extractfile(member).read()) == stdlib[relative],
                          f'Installed standard-library file differs from CPython source at {entry}')
                    observed_stdlib.add(relative)
    missing = expected.keys() - found
    check(not missing, f'Missing wheel or viewer files in {name}: {", ".join(sorted(missing))}')
    check({'LICENSE.txt', f'ensurepip/_bundled/pip-{PACKAGES["pip"][0]}-py3-none-any.whl'} <= observed_stdlib,
          f'Missing CPython notice or ensurepip in {name}')
    return {'file': name, 'sha256': release[name], 'config_digest': f'sha256:{digest}',
            'stdlib_files': len(observed_stdlib), 'python_wheel_files': len(installed),
            'viewer_files': len(viewer) if not bridge else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path, help='Prebuilt release containing both platforms and the MCP bridge')
    parser.add_argument('packet', type=Path, help='Staged upstream runtime source archives and signatures')
    args = parser.parse_args()
    release = release_files(args.package)
    source_name = 'fitness-log-source.tar.gz'
    check(source_name in release, 'Missing release source checksum')
    with tarfile.open(args.package / source_name) as source:
        packages, stdlib = verify_upstream(args.packet.resolve(), source)
        viewer = {path: sha256(read_member(source, path)) for path in (VIEWER, VIEWER_NOTICE)}
    revision = json.loads((args.package / 'debian-packages.arm64.json').read_bytes())['revision']
    check(re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', revision), 'Invalid release revision')
    images = []
    for architecture in ('arm64', 'amd64'):
        for bridge in (False, True):
            names = ('pip',) if bridge else PACKAGES
            installed = {path: digest for name in names for path, digest in packages[name][1].items()
                         if path not in PIP_REMOVED_TESTS}
            images.append(verify_image(args.package, release, revision, architecture, bridge, stdlib, installed, viewer))
    print(json.dumps({'version': 1, 'release_revision': revision, 'release_source_sha256': release[source_name],
                      'source_package_files': {name: part[2] for name, part in packages.items()},
                      'images': images}, indent=2))


if __name__ == '__main__':
    main()
