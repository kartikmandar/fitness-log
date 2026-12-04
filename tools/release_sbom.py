"""Build a CycloneDX component inventory from audited image metadata."""

from email.parser import BytesParser
from hashlib import sha256
import json
import re
from urllib.parse import quote


SCHEMA = 'https://cyclonedx.org/schema/bom-1.6.schema.json'
OS_RELEASE = 'usr/lib/os-release'
SYSTEM_PYTHON_FILE = re.compile(
    r'usr/local/lib/python3\.\d+/(?:LICENSE\.txt|site-packages/[^/]+\.dist-info/METADATA)'
)
SYSTEM_PYTHON_DIRECTORY = re.compile(
    r'usr(?:/local(?:/lib(?:/python3\.\d+(?:/site-packages(?:/[^/]+\.dist-info)?)?)?)?)?'
)


def properties(**values):
    return [{'name': f'fitnesslog:{name.replace("_", "-")}', 'value': value} for name, value in values.items()]


def component(name, version, purl, *, kind='library', **details):
    return {'type': kind, 'bom-ref': purl, 'name': name, 'version': version, 'purl': purl, **details}


def python_package(name, version, *, metadata=None):
    package_type = 'generic' if name == 'fitness-log-mcp' else 'pypi'
    purl = f'pkg:{package_type}/{name}@{quote(version, safe="")}'
    details = {} if metadata is None else {'properties': properties(metadata_sha256=sha256(metadata).hexdigest())}
    return component(name, version, purl, **details)


def system_python_components(config, files):
    versions = [item.removeprefix('PYTHON_VERSION=') for item in config['config']['Env']
                if item.startswith('PYTHON_VERSION=')]
    if len(versions) != 1 or not re.fullmatch(r'3\.\d+\.\d+', versions[0]):
        raise ValueError('The image does not identify a single CPython release')
    version = versions[0]
    prefix = f'usr/local/lib/python{version.rsplit(".", 1)[0]}/'
    if not files or any(not name.startswith(prefix) for name in files) or prefix + 'LICENSE.txt' not in files:
        raise ValueError('System Python files do not match the image runtime version')
    runtime = component('CPython', version, f'pkg:generic/cpython@{version}', kind='framework',
                        properties=properties(license_file_sha256=sha256(files[prefix + 'LICENSE.txt']).hexdigest()))
    packages = {}
    for location, data in files.items():
        if not location.endswith('/METADATA'):
            continue
        message = BytesParser().parsebytes(data, headersonly=True)
        names, versions = message.get_all('Name', []), message.get_all('Version', [])
        if (len(names) != 1 or len(versions) != 1 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', names[0])
                or not re.fullmatch(r'[0-9][A-Za-z0-9.!+_-]*', versions[0])):
            raise ValueError(f'Invalid system Python distribution metadata at {location}')
        name = re.sub(r'[-_.]+', '-', names[0]).lower()
        package = python_package(name, versions[0], metadata=data)
        if name in packages:
            raise ValueError(f'Duplicate system Python distribution {name}')
        packages[name] = package
    return [runtime, *packages.values()]


def image_sbom(inventory, config, runtime_files, *, viewer_lock=None):
    revision = inventory['revision']
    platform = inventory['platform']
    name = 'fitness-log' if viewer_lock is not None else 'fitness-log-mcp'
    root_ref = f'{name}:{revision}:{platform}'
    root = {'type': 'container', 'bom-ref': root_ref, 'name': name, 'version': revision,
            'properties': properties(platform=platform, image_config_digest=inventory['image_config_digest'])}
    os_release = runtime_files.get(OS_RELEASE, b'')
    codenames = re.findall(rb'^VERSION_CODENAME=([a-z0-9][a-z0-9-]*)$', os_release, re.MULTILINE)
    if len(codenames) != 1 or re.findall(rb'^ID=(.+)$', os_release, re.MULTILINE) != [b'debian']:
        raise ValueError('The image does not identify a single Debian release codename')
    distro = codenames[0].decode('ascii')
    packages = system_python_components(config, {name: data for name, data in runtime_files.items() if name != OS_RELEASE})
    for row in inventory['binary_packages']:
        name, version = row['package'], row['version']
        purl = f'pkg:deb/debian/{quote(name, safe="")}@{quote(version, safe=":")}?arch={row["architecture"]}&distro={distro}'
        packages.append(component(name, version, purl,
                                  properties=properties(debian_source=row['source'], debian_source_version=row['source_version'])))
    if viewer_lock is not None:
        version = viewer_lock['packages']['node_modules/three']['version']
        packages.append(component('three', version, f'pkg:npm/three@{quote(version, safe="")}'))
    else:
        packages.extend(python_package(row['name'], row['version']) for row in inventory['python_packages'])
    components = {item['bom-ref']: item for item in packages}
    if len(components) != len(packages):
        raise ValueError('The release inventory contains duplicate component identifiers')
    return {
        '$schema': SCHEMA, 'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
        'metadata': {'lifecycles': [{'phase': 'post-build'}], 'component': root},
        'components': [components[ref] for ref in sorted(components)],
        'compositions': [{'aggregate': 'incomplete', 'assemblies': [root_ref]}],
    }


def render_sbom(inventory, config, runtime_metadata, *, viewer_lock=None):
    return json.dumps(image_sbom(inventory, config, runtime_metadata, viewer_lock=viewer_lock), indent=2) + '\n'


def verify_sbom(path, inventory, config, runtime_metadata, *, viewer_lock=None):
    expected = render_sbom(inventory, config, runtime_metadata, viewer_lock=viewer_lock).encode('ascii')
    if path.read_bytes() != expected:
        raise ValueError(f'CycloneDX inventory differs from the verified image: {path.name}')
