#!/usr/bin/env python3
"""Check a Fitness Log source tar and optionally an image tar made by docker save."""

import argparse
import ast
from email.parser import BytesParser
import gzip
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import subprocess
import tarfile
import tomllib
from urllib.parse import quote

if __package__:
    from .catalog_growth import (
        FITNESS_LOG_EXERCISES, FREE_EXERCISE_DB, FREE_EXERCISE_DB_ADDITIONS, LEGACY_IMPORTED_IDS,
        OPENBODY_FREE_CROSSWALK, SOURCE_PROFILES, stable_id,
    )
    from .import_catalog import EXCLUDED_IDS, PAGES, SNAPSHOT, SNAPSHOT_SHA256, build_catalog, render, validate_rated_coverage
    from .feeel_credits import MANIFEST as FEEEL_CREDITS, verify_credits
    from .openexercisedb_lineage import (
        ATTRIBUTION_PATH, COMPATIBILITY_CREDITS_PATH, HISTORICAL_AUTHORS_PATH, RENAMED_CREDITS_PATH,
        verify_release_notices, verify_renamed_release_notice,
    )
    from .release_sbom import OS_RELEASE, SYSTEM_PYTHON_DIRECTORY, SYSTEM_PYTHON_FILE, verify_sbom
else:
    from catalog_growth import (
        FITNESS_LOG_EXERCISES, FREE_EXERCISE_DB, FREE_EXERCISE_DB_ADDITIONS, LEGACY_IMPORTED_IDS,
        OPENBODY_FREE_CROSSWALK, SOURCE_PROFILES, stable_id,
    )
    from import_catalog import EXCLUDED_IDS, PAGES, SNAPSHOT, SNAPSHOT_SHA256, build_catalog, render, validate_rated_coverage
    from feeel_credits import MANIFEST as FEEEL_CREDITS, verify_credits
    from openexercisedb_lineage import (
        ATTRIBUTION_PATH, COMPATIBILITY_CREDITS_PATH, HISTORICAL_AUTHORS_PATH, RENAMED_CREDITS_PATH,
        verify_release_notices, verify_renamed_release_notice,
    )
    from release_sbom import OS_RELEASE, SYSTEM_PYTHON_DIRECTORY, SYSTEM_PYTHON_FILE, verify_sbom


CATALOG = 'app/data/catalog.json'
# Keep the export reproducible while honoring explicit per-path attributes.
GIT_ARCHIVE = ('-c', 'core.autocrlf=false', '-c', 'core.eol=lf', '-c', 'tar.umask=0002', 'archive', '--format=tar')
DPKG_STATUS = PurePosixPath('var/lib/dpkg/status')
DEBIAN_NAME = r'[a-z0-9][a-z0-9+.-]+'
DEBIAN_VERSION = r'(?:[0-9]+:)?[0-9][A-Za-z0-9.+~:-]*'
DEBIAN_SOURCE = re.compile(rf'({DEBIAN_NAME})(?:\s+\(({DEBIAN_VERSION})\))?')
DEBIAN_FIELDS = {'package', 'status', 'architecture', 'version', 'source'}
IMAGE_REVISION_LABEL = 'org.opencontainers.image.revision'
CATALOG_NOTICE = 'app/data/CATALOG-LICENSES.txt'
MIT_NOTICE = 'app/data/workout-database.MIT.txt'
WRAPPER = 'clients/android/gradle/wrapper/gradle-wrapper.jar'
WRAPPER_SHA256 = '621008afc4f5d59357fcf06ffa644dd5aade5e091bdc363742710445f73cdaf8'
EXCLUDED_SNAPSHOTS = {
    'openbody.json.gz': {
        'sha1': b'10ddbfffc94c8c959af9485db50e7ed6a9242725',
        'sha256': b'1015920ea7dd7c516f3be0a6225528df0b5dca3b29c8c67134fa27fc2512f4a0',
    },
    'open-activity-reviewed.json.gz': {
        'sha1': b'14a9dad70b3eea8be53d1c2cd9483fc1ff77f8bd',
        'sha256': b'fac078ebe8ae521843b78ab23e0fb935c9caff10b5009a93982a063fe14c140c',
    },
    'openexercisedb-202610292118.json.gz': {
        'sha1': b'b5e31f45e94db2c19e0d02fdedcfcc5a5da785b0',
        'sha256': b'94fc5e8012925063787efee62b25e3070c8b7762440ef673bd9758f06493ce73',
    },
}
# Earlier selections used the current path, including the Wger export before field minimization
# and the Workout Database snapshot before the suspension replacements.
SUPERSEDED_REVIEWED_SNAPSHOT_BLOBS = {
    'sha1': {
        b'd3422d3acf24a5b6035ababe9f035bf2046400ab',
        b'7b1b1754e2247dd80879c3209cc194436d291a32',
        b'6d0a7d303ebf86e144bbee7a33be45f2f4149daf',
        b'bd0b4ba00d417648f2bc93139bf79232b7e3a42f',
        b'155f9de9ef445429e8a3639aa22d1ae946c7a724',
        b'5154b71d2a7d2d05abf7ccd578b9cef4cdd77693',
        b'8906f4ba56932f23e562c11158d5fb8b26a8de31',
        b'43dab2f4d49bf4afda647092f7c3e1479d49bccb',
        b'635e8cd25650fe5588f7ec27105d697c6b4116a4',
        b'9fa4a73763d16c127ba79cb5e75c972d37711b55',
        b'1712dee505b55c133c0ba2309b02eaca90c4468c',
        b'55b0349229e111bb405b7a83c7f55e7743816802',
        b'0f7778bc81f2015f6daf03f8e2695f7617b874c6',
    },
    'sha256': {
        b'6380b140c2fcc75288710d6b5aa8b57816812e91ddd976595ab93cb363a7e61d',
        b'f8ad5d53eef1b9ed5750a61227d32482eb2b52ff7dbfe95372bf6408ebb7d9fc',
        b'ff91f7c5220dd23bcb47680c1ea62d1a522d5bf8564965cbcd9d8a95dd612efc',
        b'caf773b69e27dcc727736b8dc75eb597350c79bccfe3f97a6da95f4365003f59',
        b'e58cdf7938a147fc00bab51198b5c1ef5df2e7cf35e8fcd8ae55ee109140c2a7',
        b'51eadc0c7912761da97128de8a9a1ea3e0e0751d3b24f90897b90db4b0a8cc60',
        b'a7601bb6384cf36e26dfcd2faa8d088b1702dbcf9a0442e221bb2524cdc3a292',
        b'2be666a4addf800087b3b5dd7991aeaa134317ab1478d4af6bef54037c11875c',
        b'aa253faa8f59e5604330857d293214e4e740c8f174813d20387a7ebbc9327c65',
        b'5623f3f2647002292bb42716050103877229c5e7636af59adc033b44414c6899',
        b'73dcb29f6b124b5d82b397dbcc2d734931fa30a97645490b3b0a790c2214f8b2',
        b'a8693ff129391fe4e9f703bd5603d3bbb4431bb5ea7a570154e0a9c6ff195872',
        b'4ff8fac83776973c918f90c024f5a7daeff4f9ee043da45d65a59a27abf25aad',
    },
}
# Git blob IDs of the known generated catalogs containing excluded active material.
# This also recognizes those exact versions when they are saved at a different path.
EXCLUDED_CATALOG_BLOBS = {
    'sha1': {
        b'0308fa85b1faec4e32537e6e6b955a61c9ebe751',
        b'1a514bc9959e1b633ce96ab8f113180933197cc5',
        b'1b450b61eb0ca0456db1d05418ca840dd56dadc0',
        b'23283d5b94a3782841915b7de305f13709b07bc1',
        b'3e6fcafa61ee91287d2028aa37a587534d4a3e2f',
        b'41f1254643c722606d2867bf0edae0b160cbff21',
        b'5ac8c1d3303a770b37872c172d444f28a96b1cea',
        b'70712ff3dcff35a51a67bc031f1d40ee5d25a3da',
        b'7c53f1edb2a8f18cfff439f5ed3ef42f83e417da',
        b'820d482f3f7bb01ae212cbae2c4a1274e7f9c749',
        b'82db845a4661bf569dcf3b12c3a762645cb5d880',
        b'9e206bc9ee94fc568cd526ad0c362d8859c8a9f9',
        b'910fffa9b3f1ca4a3960939c5761188bbe6c4b2a',
        b'a3208151216d2a1b951a1c6759824576c8a9a991',
        b'a46dd61501fc4094654ce5fe88095c01e2af65dc',
        b'a7fd34e63a03d3cd69a61a8b2d9888ade41205e3',
        b'a83ca9bb3b7628a9267500263f3ebd5a696c82ec',
        b'ae24e39eb7888391bd1630a40d550f7b4c26de7a',
        b'cd8bb20c96166530151ad3fcd15fa9d984b62685',
        b'ca44a99da0f6af3093620d637007dda59ad1f03d',
        b'cefb1224c01e14c26a8aabd6eb22702efe732ffc',
        b'598eb6cfd2836dd4cc0c7cd210694fc86b9d5bb2',
        b'd0c34325e0be5aabd5c14ee42e21e5d9f27b1cbd',
        b'd98b43eab6a557ffba2afe9d6d7acd84babd92f4',
        b'd62d7bbb6ba90ef63fcf1dd2354cc79e2430aeaa',
        b'e013f5b00d1fd8c1aa67c5a6c344db853a5926f5',
        b'e25b9384cfc8cf9cc7174390494ed9f1ae28b0c6',
        b'19481edb40f7b4fef5eba7765bdb5001ca757b97',
        b'420b1086f6d0f554b14fc5febcc851a9171694fa',
        b'f222d966cf65e2797e5bb70482666927df7266bf',
        b'613c02abc1a56cecd8141a7e124212294f07ac3d',
    },
    'sha256': {
        b'679ec37972194301dc5a6ff9bafa84944f77133157f32eb5f05a7794458d4827',
        b'52103a2e19a4590e32a80af10db5fedf7b156f81c3d0e8c41d7c5b5b9311a8c1',
        b'c93508c2f9601e5bafefa6301fdddb0e95202657c7e46fdee8f27a619d250186',
        b'c22a4195b0b633000bae5e54cabc13bf56803e4d739d6c15d53374fba953d83e',
        b'7474aeb1695702224b4403c667f7e908d45cf0edd8d3c361d6933a2b3b59a21b',
        b'2bf7bd193cff8f17c235eeac85d059b5ee6aa6d8579daa4bde50807632e69655',
        b'9d3ad6b4be83b526ab2d062c9b83d638013e8af0e703efe2fb950617f1f9860e',
        b'3b8436f92ecd36685c7d5e951c592c6250c4ad0863113c2dfef3a679db368e35',
        b'dde606cba49c3ca0b0dabb34ddf4d94fe440c6f32d941a5dbcc6b7fbe156aa07',
        b'b947e2fc1952989d3def0ff56892177122c8944c613832e8537bf62ab77e4647',
        b'a48298196989eb4417374e1a2a2e5736660af648a0e8b9e3cf97aaeea3bdc474',
        b'f28e4bc93ed82136b0213c4a710f1893f551452d37fa0609169dce478e9eacbd',
        b'059a68cc8c871341212694a06206169ef21129e80ffa5af29e14c553c3223e74',
        b'e0311011659aec92fa1217baca85138b1d18cadba5bb756c4f56f01606624360',
        b'da1dbaf60f9aa0332f1989ce9ce3f83db3269fc81021fdfeacde81280012a662',
        b'7a86ba39a48a0c04a38d92af9599797887d1ff46a36b902bbd574b219e474c17',
        b'fbf8eb86ec6659ee964d12d596da04f7bda7251a45a8f695ee0be821bb88f340',
        b'd7bbba90649039679e233e5dd412c5517d366491879d1f16fb501b71755b0008',
        b'29c192d898742680090bdd2074739cfca5edc2b8668984b16bb3022380d50706',
        b'a718173d5c01baec6425567330f5fc7bd56c909ec1d00cae1ab2d0b8a25d1d82',
        b'1aa1d8350e15f247a3446749b59595fb83e19b323f76c3db2689dffd833bde07',
        b'e84b27c4882adf0c6d02bf4a09f7ab617d9210223dc877157b95edf25077ccec',
        b'94b50d190b722a840c382ab4a63591f135be7fd72daf59f74eaedd3667732187',
        b'dfedea39aaaa4f29c10a8a71863b6eba19df01f0538dbacaa60d13367b9c117a',
        b'd87616854acecf23cf020a60a260b84dbf0e37985ead426b061ec1eabafd023b',
        b'a7891cee63c510c24c43044d346783bf17bf35413b14d1aa747ef682ed9fd858',
        b'd30446e567ba0a32a134d0332b351d3a9b76d368846d0513469a7b6b92e607fd',
        b'0409af3b365f53b0ce653c564f8002c7ea6db69ffa95923f3f788334671d5d75',
        b'2cb3ea3260617aae45b9e18dfe03e4380a162c554ffe15f990b3a156355e5cda',
        b'2df5361e175f5e03a3a0662908a057b4ef5d44c3fe102d9a0e29b2044942056a',
        b'b902d467c9264887af5592dca4a0f172354aa079280e21532f52b5c2b1235cdc',
    },
}
legacy_imports = json.loads(LEGACY_IMPORTED_IDS.read_bytes())
REPLACED_WORKOUTDB_IDS = frozenset(identity for identity in legacy_imports['redirects'].keys() | legacy_imports['retired'].keys()
                                  if identity.startswith('workoutdb-'))
MODEL_POSTERS = {
    'band-resisted-push-up',
    'ab-wheel-rollout', 'band-assisted-pull-up', 'barbell-hip-thrust', 'barbell-overhead-press',
    'barbell-romanian-deadlift', 'bird-dog', 'bodyweight-bulgarian-split-squat', 'bodyweight-split-squat', 'bodyweight-squat', 'dumbbell-bench-press', 'kneeling-band-lat-pulldown', 'low-platform-step-up',
    'band-pull-apart', 'bent-over-two-dumbbell-row', 'cable-lat-pulldown', 'cable-pallof-press', 'chin-up', 'conventional-deadlift', 'cycling', 'dead-bug', 'dumbbell-biceps-curl', 'dumbbell-floor-press',
    'dumbbell-goblet-squat',
    'dumbbell-lateral-raise', 'dumbbell-romanian-deadlift', 'dumbbell-split-squat', 'flat-barbell-bench-press', 'forearm-plank', 'forward-lunge', 'forward-step-down-heel-tap', 'glute-bridge-march', 'hanging-knee-raise', 'hanging-leg-raise', 'high-bar-back-squat', 'high-plank', 'hollow-body-hold', 'incline-push-up', 'inverted-row',
    'kettlebell-swing', 'knee-push-up', 'lying-leg-raise', 'machine-back-extension', 'machine-chest-press', 'machine-leg-curl', 'machine-leg-extension', 'machine-leg-press', 'mountain-climbers', 'negative-pull-up', 'parallel-bar-dips', 'pull-up',
    'pike-push-up', 'prone-ywt-raises', 'resistance-band-face-pull', 'reverse-crunch', 'reverse-lunge', 'reverse-snow-angel', 'scapular-pull-up', 'seated-cable-row', 'single-arm-dumbbell-row', 'single-leg-glute-bridge', 'single-leg-romanian-deadlift', 'side-lunge', 'side-plank', 'standard-skipping', 'standing-anti-rotation-hold', 'standing-machine-calf-raise', 'wall-sit',
}
SHARED_MODEL_POSTERS = {
    'band-terminal-knee-extension': 'bodyweight-squat',
    'single-leg-calf-raise': 'double-leg-calf-raise',
}
SNAPSHOTS = {
    f'tools/catalog-sources/{SNAPSHOT.name}': SNAPSHOT_SHA256,
    **{f'tools/catalog-sources/{p["snapshot"]}': p['snapshot_sha256'] for p in (
        *SOURCE_PROFILES.values(), FREE_EXERCISE_DB, FREE_EXERCISE_DB_ADDITIONS, OPENBODY_FREE_CROSSWALK,
    )},
}
PRIVATE_PARTS = {'private', 'backups', 'secrets', '.git', '.ssh', 'exercise-audio', 'apple_health_export'}
PRIVATE_FILES = {'owner-password', 'health-token', 'export.xml', 'export_cda.xml', 'keystore.properties'}
PRIVATE_SUFFIXES = {
    '.aac', '.aiff', '.aif', '.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav',
    '.mobileprovision', '.provisionprofile', '.p12', '.pfx', '.pem', '.key', '.jks', '.keystore',
    '.apk', '.aab', '.ipa', '.xlsx', '.xls', '.zip', '.tgz', '.tar', '.7z', '.rar', '.xz', '.bz2', '.zst',
    '.bundle', '.pack',
}


def private_path(path):
    name = path.name.casefold()
    return (
        any(part.casefold() in PRIVATE_PARTS for part in path.parts)
        or name in PRIVATE_FILES or name == '.env' or name.startswith('.env.')
        or re.search(r'\.(?:db|sqlite3?)(?:[-.]|$)', name) is not None
        or any(name.endswith(suffix) for suffix in PRIVATE_SUFFIXES)
        or (path.suffix.casefold() in {'.csv', '.json', '.xml'} and 'export' in name
            and ('health' in name or 'workout' in name))
    )


def safe_path(member):
    path = PurePosixPath(member.name)
    if path.is_absolute() or '..' in path.parts:
        raise ValueError(f'Unsafe archive path {member.name}')
    return path


def read_member(archive, name):
    member = archive.getmember(name)
    if not member.isfile():
        raise ValueError(f'Expected a regular file at {name}')
    with archive.extractfile(member) as content:
        return content.read()


def verify_glb(archive, name):
    raw = read_member(archive, name)
    if len(raw) < 20:
        raise ValueError(f'Unexpected GLB header at {name}')
    magic, version, _, length, kind = struct.unpack_from('<4sIII4s', raw)
    if (magic, version, kind) != (b'glTF', 2, b'JSON') or length > 2_000_000:
        raise ValueError(f'Unexpected GLB header at {name}')
    model = json.loads(raw[20:20 + length])
    attribution = model['asset'].get('copyright', '')
    if ('Fitness Log contributors, MIT' not in attribution or model.get('images')
            or any('uri' in buffer for buffer in model.get('buffers', []))):
        raise ValueError(f'Review GLB attribution and media at {name}')
    compressed_size = len(gzip.compress(raw, compresslevel=6, mtime=0))
    if compressed_size >= 150 * 1024:
        raise ValueError(f'{name} uses {compressed_size:,} bytes with serving gzip and must be below 150 KiB')


def source_inventory(archive):
    files = set()
    for member in archive:
        path = safe_path(member)
        name = path.as_posix()
        if private_path(path):
            raise ValueError(f'Excluded release path {name}')
        if member.isdir():
            continue
        if not member.isfile() or name in files:
            raise ValueError(f'Unexpected archive member {name}')
        if path.suffix.casefold() in {'.gz', '.jar'} and name not in {*SNAPSHOTS, WRAPPER}:
            raise ValueError(f'Unreviewed compressed artifact {name}')
        files.add(name)
    return files


def has_excluded_active_catalog_material(rows):
    # Compatibility redirects and historical logging defaults stay outside these rows.
    active = json.dumps(rows, ensure_ascii=False).casefold()
    origins = (source.get('id') for row in rows
               for source in (row.get('source'), *row.get('source_aliases', [])) if isinstance(source, dict))
    return (
        'openactivity-' in active
        or 'openworkoutsystem/open-activity-library' in active
        or any(f'"{id_}"' in active for id_ in REPLACED_WORKOUTDB_IDS)
        or any(stable_id('workoutdb', source_id) in REPLACED_WORKOUTDB_IDS for source_id in origins
               if isinstance(source_id, str))
        or any(f'"oedb-{id_}"' in active or f'"{PAGES.casefold()}exercise-search.html#exercise-{id_}"' in active
               for id_ in EXCLUDED_IDS)
    )


def verify_generated_catalog(archive):
    # Rebuild with the invoking audit's importer. The archive supplies data only.
    def read_source(path):
        return read_member(archive, f'tools/catalog-sources/{path.name}')

    catalog = build_catalog(gzip.decompress(read_source(SNAPSHOT)), read_source=read_source)
    if read_member(archive, CATALOG) != render(catalog).encode('utf-8'):
        raise ValueError('Generated catalog differs from the archived reviewed inputs')
    return catalog


def verify_source(archive):
    files = source_inventory(archive)
    for name, expected in SNAPSHOTS.items():
        if sha256(gzip.decompress(read_member(archive, name))).hexdigest() != expected:
            raise ValueError(f'Source checksum mismatch at {name}')
    if sha256(read_member(archive, WRAPPER)).hexdigest() != WRAPPER_SHA256:
        raise ValueError('Gradle wrapper differs from the reviewed upstream artifact')

    catalog = verify_generated_catalog(archive)
    if catalog['dataset_license'] != 'CC-BY-SA-4.0' or any(
        {'images', 'media', 'instructions', 'description'} & exercise.keys() for exercise in catalog['exercises']
    ):
        raise ValueError('Review catalog license and fields')
    rated = validate_rated_coverage(catalog)
    if (set(catalog["sources"]) != {"openexercisedb", "fitnesslog", *SOURCE_PROFILES}
            or has_excluded_active_catalog_material(catalog["exercises"])):
        raise ValueError("Catalog includes material outside its reviewed source profiles")
    notice = read_member(archive, CATALOG_NOTICE)
    verify_credits(catalog, read_member(archive, f'tools/catalog-sources/{FEEEL_CREDITS.name}'), notice.decode('utf-8'))
    verify_release_notices(
        read_member(archive, ATTRIBUTION_PATH), read_member(archive, HISTORICAL_AUTHORS_PATH),
        read_member(archive, COMPATIBILITY_CREDITS_PATH), notice,
    )
    verify_renamed_release_notice(read_member(archive, RENAMED_CREDITS_PATH), notice)
    if b'openworkoutsystem/open-activity-library' in notice.lower():
        raise ValueError('Catalog notice still declares the excluded source')
    yoga = catalog['sources']['openyoga']
    yoga_base = f"{yoga['url']}/blob/{yoga['revision']}/"
    yoga_notice = ('Steve Ryan and Open Yoga Poses contributors', yoga['attribution'],
                   yoga_base + yoga['source_file'], yoga_base + 'LICENSE-DATA')
    if any(item.encode('utf-8') not in notice for item in yoga_notice):
        raise ValueError('Catalog notice needs the supplied Open Yoga credit, catalog and data license')
    if read_member(archive, MIT_NOTICE).strip() not in notice:
        raise ValueError('Catalog notice needs the full Workout Database MIT notice')
    if source := catalog['sources'].get('fitnesslog'):
        selected = read_member(archive, f'tools/catalog-sources/{FITNESS_LOG_EXERCISES.name}')
        if (source['snapshot_sha256'] != sha256(selected).hexdigest()
                or b'Fitness Log reviewed exercise variants' not in notice):
            raise ValueError('Fitness Log exercise variants need the matching source manifest and license notice')
    for name in ('LICENSE', 'docs/catalog/CC-BY-SA-4.0.txt', 'app/plate-calculator.js', 'app/workout-screen-awake.js'):
        read_member(archive, name)
    if b'The MIT License' not in read_member(archive, 'app/animations/THIRD_PARTY_NOTICES.txt'):
        raise ValueError('Three.js MIT notice missing')

    renderer = ast.parse(read_member(archive, 'tools/render_exercise_demos.py'))
    registry = next(node.value for node in renderer.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == 'DEMOS' for target in node.targets))
    demos = {ast.literal_eval(key) for key in registry.keys}
    expected_rasters = {f'app/exercise-demos/{demo}{suffix}' for demo in demos for suffix in ('.gif', '-still.webp')}
    for poster_name in MODEL_POSTERS | SHARED_MODEL_POSTERS.keys():
        model = SHARED_MODEL_POSTERS.get(poster_name, poster_name)
        path = f'app/exercise-demos/{poster_name}-still.webp'
        expected_rasters.add(path)
        poster = read_member(archive, path)
        if poster[:4] != b'RIFF' or poster[8:12] != b'WEBP' or f'app/animations/{model}.glb' not in files:
            raise ValueError(f'Review the detailed model and WebP fallback for {poster_name}')
    if {name for name in files if name.startswith('app/exercise-demos/')} != expected_rasters:
        raise ValueError('Review fallback media against the renderer registry')
    glbs = sorted(name for name in files if name.startswith('app/animations/') and name.endswith('.glb'))
    for name in glbs:
        verify_glb(archive, name)

    image_sources = {name: name for name in files if name.startswith('app/')}
    image_sources.update({f'app/{name}': name for name in ('LICENSE', 'requirements.txt')})
    image_sources.update({f'usr/share/licenses/fitness-log/{name.removeprefix("docs/")}': name
                          for name in files if name.startswith('docs/catalog/')})
    print(f'Source: {len(files)} files, {len(SNAPSHOTS)} pinned snapshots, {len(catalog["exercises"])} exercises ({rated} rated), '
          f'{len(glbs)} GLBs and {len(expected_rasters)} fallback images')
    return {path: sha256(read_member(archive, name)).hexdigest() for path, name in image_sources.items()}


def verify_image(archive, expected, *, read_debian_status=False, runtime_metadata=None):
    manifest = json.loads(read_member(archive, 'manifest.json'))
    if len(manifest) != 1:
        raise ValueError('Save one image platform at a time')
    layers = manifest[0]['Layers']
    found = set()
    status = None
    for filename in layers:
        verified_layer = set()
        status_replacement = None
        status_removed = False
        removed = set()
        runtime_layer = {}
        with tarfile.open(fileobj=archive.extractfile(filename), mode='r|*') as layer:
            for member in layer:
                path = safe_path(member)
                name = path.as_posix()
                if path.name.casefold() in PRIVATE_FILES or 'apple_health_export' in path.parts or 'exercise-audio' in path.parts:
                    raise ValueError(f'Excluded image path {name}')
                if path.name.startswith('.wh.'):
                    target = path.parent if path.name == '.wh..wh..opq' else path.with_name(path.name[4:])
                    if any(target.as_posix() == installed or target in PurePosixPath(installed).parents for installed in found):
                        raise ValueError(f'Image layer removes files verified in an earlier layer at {name}')
                    if read_debian_status and (target == DPKG_STATUS or target in DPKG_STATUS.parents):
                        status_removed = True
                    if runtime_metadata is not None:
                        removed.add(target)
                if runtime_metadata is not None:
                    if name == OS_RELEASE or SYSTEM_PYTHON_FILE.fullmatch(name):
                        if name in runtime_layer or not member.isfile() or not 0 < member.size <= 2 * 1024 * 1024:
                            raise ValueError(f'Expected one regular runtime metadata or license file at {name}')
                        with layer.extractfile(member) as content:
                            runtime_layer[name] = content.read()
                    if SYSTEM_PYTHON_DIRECTORY.fullmatch(name) and not member.isdir():
                        raise ValueError(f'A parent of system Python metadata is not a directory at {name}')
                if read_debian_status and path == DPKG_STATUS:
                    if status_replacement is not None or not member.isfile() or not 0 < member.size <= 16 * 1024 * 1024:
                        raise ValueError('Expected one regular Debian package database per image layer')
                    with layer.extractfile(member) as content:
                        status_replacement = content.read()
                if read_debian_status and path in DPKG_STATUS.parents and not member.isdir():
                    raise ValueError('A parent of the Debian package database is not a directory')
                in_app = path.parts[:1] == ('app',)
                in_data = path.parts[:1] == ('data',)
                in_notices = path.parts[:4] == ('usr', 'share', 'licenses', 'fitness-log')
                if not (in_app or in_data or in_notices):
                    continue
                if not private_path(path) and member.isdir():
                    continue
                if not member.isfile() or name not in expected:
                    raise ValueError(f'Unexpected file in image application or data path {name}')
                with layer.extractfile(member) as content:
                    if sha256(content.read()).hexdigest() != expected[name]:
                        raise ValueError(f'Image file differs from source at {name}')
                verified_layer.add(name)
        found.update(verified_layer)
        if status_removed:
            status = None
        if status_replacement is not None:
            status = status_replacement
        if runtime_metadata is not None:
            for name in list(runtime_metadata):
                path = PurePosixPath(name)
                if path in removed or any(parent in removed for parent in path.parents):
                    del runtime_metadata[name]
            runtime_metadata.update(runtime_layer)
    if missing := expected.keys() - found:
        raise ValueError(f'Image omitted expected files: {", ".join(sorted(missing))}')
    if read_debian_status and status is None:
        raise ValueError('Image lacked a final Debian package database')
    print(f'Image: {len(layers)} layers, {len(found)} verified app and notice files, empty /data')
    return status


def dpkg_paragraphs(status):
    fields = {}
    current = None
    for line in status.decode('utf-8').split('\n'):
        if not line:
            if fields:
                yield fields
            fields = {}
            current = None
        elif line.startswith((' ', '\t')):
            if current is None or current in DEBIAN_FIELDS:
                raise ValueError('Invalid continuation in the Debian package database')
        else:
            name, separator, value = line.partition(':')
            if not separator or not re.fullmatch(r'[A-Za-z0-9-]+', name):
                raise ValueError('Invalid field in the Debian package database')
            current = name.casefold()
            if current in DEBIAN_FIELDS:
                if current in fields:
                    raise ValueError('Duplicate field in the Debian package database')
                fields[current] = value.strip()
    if fields:
        yield fields


def debian_packages(status, architecture):
    packages = {}
    for paragraph in dpkg_paragraphs(status):
        state = paragraph.get('status', '').split()
        if len(state) != 3:
            raise ValueError('Invalid status in the Debian package database')
        if state[2] != 'installed':
            continue
        package = paragraph.get('package', '')
        binary_arch = paragraph.get('architecture', '')
        version = paragraph.get('version', '')
        source = DEBIAN_SOURCE.fullmatch(paragraph.get('source', package))
        if (state[1] != 'ok' or binary_arch not in (architecture, 'all') or not re.fullmatch(DEBIAN_NAME, package)
                or not re.fullmatch(DEBIAN_VERSION, version) or source is None or (package, binary_arch) in packages):
            raise ValueError('Invalid or duplicate installed Debian package for the image platform')
        packages[package, binary_arch] = {'package': package, 'architecture': binary_arch, 'version': version,
                                          'source': source[1], 'source_version': source[2] or version}
    if not packages:
        raise ValueError('The Debian package database contains no installed packages')
    return [packages[key] for key in sorted(packages)]


def debian_image_inventory(config_bytes, status):
    config = json.loads(config_bytes)
    arch = config.get('architecture')
    revision = (config.get('config', {}).get('Labels') or {}).get(IMAGE_REVISION_LABEL, '')
    if (config.get('os') != 'linux' or arch not in ('arm64', 'amd64') or not isinstance(revision, str)
            or not re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', revision)):
        raise ValueError('Debian inventory requires a Linux image with a full public release revision')
    binaries = debian_packages(status, arch)
    sources = sorted({(row['source'], row['source_version']) for row in binaries})
    return {
        'version': 1,
        'platform': f'linux/{arch}',
        'revision': revision,
        'image_config_digest': f'sha256:{sha256(config_bytes).hexdigest()}',
        'dpkg_status_sha256': sha256(status).hexdigest(),
        'binary_packages': binaries,
        'source_packages': [{'package': name, 'version': version,
                             'snapshot_url': f'https://snapshot.debian.org/package/{name}/{quote(version, safe="")}/'}
                            for name, version in sources],
    }


def image_config_bytes(archive):
    manifest = json.loads(read_member(archive, 'manifest.json'))
    if len(manifest) != 1:
        raise ValueError('Save one image platform at a time')
    return read_member(archive, manifest[0]['Config'])


MCP_SITE = 'opt/fitness-log-mcp/lib/python3.13/site-packages/'
MCP_NOTICES = 'usr/share/licenses/fitness-log-mcp/'
MCP_SOURCE = 'clients/mcp/'
MCP_CPYTHON_NOTICE = 'usr/local/lib/python3.13/LICENSE.txt'
MCP_CPYTHON_RELEASE_NOTICE = MCP_NOTICES + 'CPython-3.13.18-LICENSE.txt'
MCP_SBOM_MANIFEST = MCP_SOURCE + 'notices/native-wheel-sboms.json'
# These lock entries target Windows and Emscripten, respectively. The bridge uses Linux CPython 3.13.
MCP_OTHER_PLATFORMS = {'pywin32', 'httpx2-jsfetch'}


def mcp_image_tag(revision, platform):
    return f'fitness-log-mcp-local:{revision[:12]}-{platform.split("/")[1]}'


def mcp_expected_files(archive):
    expected_paths = {MCP_NOTICES + 'LICENSE': MCP_SOURCE + 'LICENSE', MCP_NOTICES + 'uv.lock': MCP_SOURCE + 'uv.lock'}
    notices_prefix = MCP_SOURCE + 'notices/'
    for member in archive:
        name = member.name
        if member.isfile() and name.startswith(MCP_SOURCE + 'src/fitness_log_mcp/'):
            expected_paths[MCP_SITE + name.removeprefix(MCP_SOURCE + 'src/')] = name
        if member.isfile() and name.startswith(notices_prefix):
            expected_paths[MCP_NOTICES + name.removeprefix(notices_prefix)] = name
    expected = {path: sha256(read_member(archive, name)).hexdigest() for path, name in expected_paths.items()}
    lock = tomllib.loads(read_member(archive, MCP_SOURCE + 'uv.lock').decode())
    locked_packages = {row['name']: row['version'] for row in lock['package'] if row['name'] not in MCP_OTHER_PLATFORMS}
    dockerfile = read_member(archive, MCP_SOURCE + 'Dockerfile').decode()
    bases = re.findall(r'(?m)^FROM (\S+@sha256:[a-f0-9]{64})(?: AS \w+)?$', dockerfile)
    if len(bases) != 3 or bases[1] != bases[2] or not bases[2].startswith('python:3.13.'):
        raise ValueError('MCP inventory requires a pinned uv builder and matching Linux CPython 3.13 build and runtime bases')
    reviewed_sboms = json.loads(read_member(archive, MCP_SBOM_MANIFEST))
    return expected, locked_packages, bases[0], bases[-1], reviewed_sboms


def mcp_python_inventory(metadata, files, locked_packages):
    packages = {}
    for directory, content in metadata.items():
        message = BytesParser().parsebytes(content, headersonly=True)
        name = re.sub(r'[-_.]+', '-', message.get('Name', '').lower())
        version = message.get('Version')
        if name in packages or name not in locked_packages or version != locked_packages[name]:
            raise ValueError(f'Unexpected MCP Python distribution or version: {name}')
        prefix = directory + '/licenses/'
        notices = {path.removeprefix(prefix): checksum for path, checksum in files.items() if path.startswith(prefix)}
        if not notices or any(name not in notices for name in message.get_all('License-File', [])):
            raise ValueError(f'MCP Python distribution lacks wheel license notices: {name}')
        license_type = message.get('License-Expression') or message.get('License')
        if not license_type:
            license_type = ', '.join(item.removeprefix('License :: ') for item in message.get_all('Classifier', [])
                                     if item.startswith('License :: ')) or None
        sbom_prefix = directory + '/sboms/'
        sboms = {path.removeprefix(sbom_prefix): checksum for path, checksum in files.items() if path.startswith(sbom_prefix)}
        packages[name] = {'name': name, 'version': version, 'license': license_type,
                          'notices': dict(sorted(notices.items())), 'sboms': dict(sorted(sboms.items()))}
    if missing := locked_packages.keys() - packages.keys():
        raise ValueError(f'MCP image omitted locked Python distributions: {", ".join(sorted(missing))}')
    return [packages[name] for name in sorted(packages)]


def verify_mcp_wheel_sboms(packages, reviewed_sboms, platform):
    expected = reviewed_sboms[platform]
    actual = {package['name']: {'version': package['version'], 'sboms': package['sboms']} for package in packages
              if package['name'] in expected or package['sboms']}
    if actual != expected:
        names = sorted(name for name in actual.keys() | expected.keys() if actual.get(name) != expected.get(name))
        raise ValueError(f'Review the pinned MCP native wheel notices for {platform}: {", ".join(names)}')


def verify_mcp_image(archive, source, revision, *, runtime_metadata=None):
    """Verify one exported MCP tag and inventory the matching locked runtime and license texts."""
    expected, locked_packages, uv_image, python_image, reviewed_sboms = source
    if not isinstance(revision, str) or not re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', revision):
        raise ValueError('MCP inventory requires a source archive with a full public release revision')
    manifest = json.loads(read_member(archive, 'manifest.json'))
    if len(manifest) != 1:
        raise ValueError('Save one MCP image platform at a time')
    image = manifest[0]
    config_bytes = read_member(archive, image['Config'])
    config = json.loads(config_bytes)
    container = config.get('config') or {}
    platform = f'{config.get("os")}/{config.get("architecture")}'
    if (platform not in ('linux/amd64', 'linux/arm64') or
            (container.get('Labels') or {}).get(IMAGE_REVISION_LABEL) != revision or
            image.get('RepoTags') != [mcp_image_tag(revision, platform)]):
        raise ValueError('MCP image platform, tag or public revision does not match the source')
    if (container.get('User') != '10001:10001' or container.get('Cmd') != ['fitness-log-mcp-http', '--compose-network']
            or container.get('Volumes') or container.get('Entrypoint')
            or any(item.startswith('FITNESSLOG_') for item in container.get('Env', []))):
        raise ValueError('MCP image must use its nonroot bridge entry point with no baked runtime configuration or volumes')

    status = verify_image(archive, {}, read_debian_status=True, runtime_metadata=runtime_metadata)
    metadata = {}
    files = {}
    protected = {PurePosixPath('opt/fitness-log-mcp'), PurePosixPath(MCP_NOTICES), PurePosixPath(MCP_CPYTHON_NOTICE)}
    for filename in image['Layers']:
        with tarfile.open(fileobj=archive.extractfile(filename), mode='r|*') as layer:
            for member in layer:
                path = safe_path(member)
                name = path.as_posix()
                if path.suffix.casefold() == '.token' or path.name.casefold() in {'.env', 'agent-token'}:
                    raise ValueError(f'Agent credential file in MCP image: {name}')
                if path.name.startswith('.wh.'):
                    target = path.parent if path.name == '.wh..wh..opq' else path.with_name(path.name[4:])
                    if any(target == location or target in location.parents or location in target.parents for location in protected):
                        raise ValueError(f'Image layer removes part of the audited MCP runtime at {name}')
                in_bridge = name.startswith(('opt/fitness-log-mcp/', MCP_NOTICES))
                if in_bridge and private_path(path):
                    raise ValueError(f'Excluded MCP image path {name}')
                if in_bridge and member.isdir():
                    continue
                if (name.startswith((MCP_SITE + 'fitness_log_mcp/', MCP_NOTICES)) and name not in expected):
                    raise ValueError(f'Unexpected project source or notice in MCP image: {name}')
                interpreter_link = (member.issym() and re.fullmatch(r'opt/fitness-log-mcp/bin/python(?:3(?:\.13)?)?', name)
                                    and member.linkname in {'python', 'python3', '/usr/local/bin/python3'})
                lib_link = member.issym() and name == 'opt/fitness-log-mcp/lib64' and member.linkname == 'lib'
                if in_bridge and not member.isfile() and not (interpreter_link or lib_link):
                    raise ValueError(f'Unexpected link or special file in MCP runtime: {name}')
                if name.startswith(MCP_SITE):
                    distribution, _, item = name.removeprefix(MCP_SITE).partition('/')
                    if not distribution.endswith('.dist-info') or not (item == 'METADATA' or item.startswith(('licenses/', 'sboms/'))):
                        if name not in expected:
                            continue
                elif name not in expected and name != MCP_CPYTHON_NOTICE:
                    continue
                if name in files or not member.isfile() or not 0 < member.size <= 2 * 1024 * 1024:
                    raise ValueError(f'Expected one regular metadata, source or notice file at {name}')
                with layer.extractfile(member) as content:
                    raw = content.read()
                if name.startswith(MCP_SITE) and name.endswith('.dist-info/METADATA'):
                    metadata[name.removesuffix('/METADATA')] = raw
                files[name] = sha256(raw).hexdigest()
    if (any(files.get(name) != checksum for name, checksum in expected.items()) or
            files.get(MCP_CPYTHON_NOTICE) != expected.get(MCP_CPYTHON_RELEASE_NOTICE) or MCP_CPYTHON_NOTICE not in files):
        raise ValueError('MCP image source, lock or notice files differ from the audited source or pinned runtime')
    packages = mcp_python_inventory(metadata, files, locked_packages)
    verify_mcp_wheel_sboms(packages, reviewed_sboms, platform)
    inventory = {**debian_image_inventory(config_bytes, status), 'uv_build_image': uv_image, 'python_base_image': python_image,
                 'python_license_sha256': files[MCP_CPYTHON_NOTICE], 'lock_sha256': files[MCP_NOTICES + 'uv.lock'],
                 'additional_notices': {name.removeprefix(MCP_NOTICES): files[name] for name in sorted(expected)
                                        if name.startswith(MCP_NOTICES) and name != MCP_NOTICES + 'uv.lock'},
                 'python_packages': packages}
    print(f'MCP image: {len(packages)} locked Python distributions with notices and {len(inventory["binary_packages"])} Debian packages checked')
    return inventory


def verify_history_paths(data, *, public=False):
    paths = {part.decode('utf-8', 'surrogateescape').lstrip('\n') for part in data.split(b'\0')}
    paths.discard('')
    for name in sorted(paths):
        path = PurePosixPath(name)
        if private_path(path) or (public and path.name.casefold() in EXCLUDED_SNAPSHOTS):
            raise ValueError(f'Excluded path occurs in source history: {name}')
    return len(paths)


def verify_history(filename):
    count = verify_history_paths(filename.read_bytes())
    print(f'History: {count} unique paths checked')


def archived_files(archive):
    return {name: (sha256(read_member(archive, name)).digest(), bool(archive.getmember(name).mode & 0o111))
            for name in source_inventory(archive)}


def verify_extracted_source(archive, directory):
    reviewed = archived_files(archive)
    remaining = set(reviewed)
    pending = [directory]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(directory).as_posix()
            details = path.lstat()
            if stat.S_ISLNK(details.st_mode) or getattr(details, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f'Unexpected link in the extracted source: {name}')
            if stat.S_ISDIR(details.st_mode):
                pending.append(path)
                continue
            if name not in reviewed or not stat.S_ISREG(details.st_mode):
                raise ValueError(f'Unexpected path in the extracted source: {name}')
            with path.open('rb') as content:
                if file_digest(content, 'sha256').digest() != reviewed[name][0]:
                    raise ValueError(f'Extracted source differs from the archive at {name}')
            remaining.remove(name)
    if remaining:
        raise ValueError(f'Extracted source is missing {min(remaining)}')
    print(f'Extracted source: all {len(reviewed)} files matched the archive')


def verify_public_catalog_history(git):
    roots = set(git('rev-list', '--all').splitlines())
    roots.update(ref + b'^{tree}' for ref in git('for-each-ref', '--format=%(objectname)').splitlines())
    queries = b''.join(root + b':' + CATALOG.encode() + b'\n' for root in sorted(roots))
    # An object can have several names. Resolve the canonical path in each commit
    # and referenced tree so tagging a blob or subtree cannot disguise that path.
    listing = git('cat-file', '--batch-check=%(objectname) %(objecttype)', input=queries)
    versions = {line.partition(b' ')[0] for line in listing.splitlines() if line.endswith(b' blob')}
    for blob in sorted(versions):
        catalog = json.loads(git('cat-file', 'blob', blob))
        if not isinstance(catalog, dict) or not isinstance(catalog.get('exercises'), list):
            raise ValueError(f'Invalid generated catalog in public history: {blob.decode("ascii")}')
        if has_excluded_active_catalog_material(catalog['exercises']):
            raise ValueError(f'Excluded active material occurs in a generated catalog in public history: {blob.decode("ascii")}')


def verify_public_repo(archive, directory, *, env=None):
    def git(*args, input=None):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', directory, *args],
                                       input=input, stderr=subprocess.PIPE, env=env)

    if git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('Public repository history must be available in full')
    paths = git('log', '--all', '--full-history', '--diff-merges=separate', '--no-renames', '--format=', '--name-only', '-z')
    # A directly referenced tree can expose paths without a commit in the log.
    refs = git('for-each-ref', '--format=%(objectname)').splitlines()
    queries = b''.join(ref + b'^{}\n' for ref in refs)
    listing = git('cat-file', '--batch-check=%(objectname) %(objecttype)', input=queries)
    trees = {line.partition(b' ')[0] for line in listing.splitlines() if line.endswith(b' tree')}
    tree_paths = b''.join(git('ls-tree', '-r', '--name-only', '-z', tree) for tree in sorted(trees))
    count = verify_history_paths(paths + tree_paths, public=True)
    object_format = git('rev-parse', '--show-object-format').decode('ascii').strip()
    if object_format not in {'sha1', 'sha256'}:
        raise ValueError('Public repository uses an unreviewed Git object format')
    reachable = set(git('rev-list', '--all', '--objects', '--no-object-names').splitlines())
    if SUPERSEDED_REVIEWED_SNAPSHOT_BLOBS[object_format] & reachable:
        raise ValueError(f'Superseded reviewed catalog snapshot is reachable in the public repository: {SNAPSHOT.name}')
    for name, blobs in EXCLUDED_SNAPSHOTS.items():
        if blobs[object_format] in reachable:
            raise ValueError(f'Excluded catalog snapshot is reachable in the public repository: {name}')
    if EXCLUDED_CATALOG_BLOBS[object_format] & reachable:
        raise ValueError('Excluded generated catalog blob is reachable in the public repository')
    verify_public_catalog_history(git)
    tracked = {entry.partition(b'\t')[2].decode('utf-8', 'surrogateescape')
               for entry in git('ls-tree', '-r', '-z', '--full-tree', 'HEAD').split(b'\0') if entry}
    reviewed = archived_files(archive)
    with tarfile.open(fileobj=BytesIO(git(*GIT_ARCHIVE, 'HEAD'))) as public:
        if tracked != reviewed.keys() or archived_files(public) != reviewed:
            raise ValueError('Public repository HEAD does not match the reviewed source archive')
    print(f'Public repository: reviewed HEAD matches, {count} reachable paths and {len(reachable)} objects checked')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_tar', help='Unprefixed tar from git archive')
    parser.add_argument('--image-tar', help='Single-platform tar from docker image save')
    parser.add_argument('--debian-inventory', type=Path, help='Verify the supplied Debian inventory against the image')
    parser.add_argument('--app-sbom', type=Path, help='Verify the supplied app CycloneDX component inventory')
    parser.add_argument('--mcp-image-tar', help='Single-platform prebuilt MCP bridge image archive')
    parser.add_argument('--mcp-inventory', type=Path, help='Verify the supplied MCP runtime and notice inventory')
    parser.add_argument('--mcp-sbom', type=Path, help='Verify the supplied MCP CycloneDX component inventory')
    parser.add_argument('--history-paths', type=Path, help='NUL-delimited paths from git log --full-history --name-only -z')
    parser.add_argument('--extracted-source', type=Path, help='Verify every file in an extracted source directory')
    parser.add_argument('--public-repo', type=Path, help='Verify the intended public repository and all reachable refs')
    args = parser.parse_args()
    if (args.debian_inventory or args.app_sbom) and not args.image_tar:
        parser.error('App inventory verification requires --image-tar')
    if (args.mcp_inventory or args.mcp_sbom) and not args.mcp_image_tar:
        parser.error('MCP inventory verification requires --mcp-image-tar')
    try:
        with tarfile.open(args.source_tar, 'r:*') as archive:
            expected = verify_source(archive)
            source_revision = archive.pax_headers.get('comment')
            if args.app_sbom:
                viewer_lock = json.loads(read_member(archive, 'tools/motion/package-lock.json'))
            if args.mcp_image_tar:
                expected_mcp = mcp_expected_files(archive)
            if args.extracted_source:
                verify_extracted_source(archive, args.extracted_source)
            if args.public_repo:
                verify_public_repo(archive, args.public_repo)
        if args.image_tar:
            with tarfile.open(args.image_tar, 'r:*') as archive:
                runtime_metadata = {} if args.app_sbom else None
                status = verify_image(archive, expected, read_debian_status=bool(args.debian_inventory or args.app_sbom),
                                      runtime_metadata=runtime_metadata)
                if args.debian_inventory or args.app_sbom:
                    config = image_config_bytes(archive)
                    inventory = debian_image_inventory(config, status)
                    if inventory['revision'] != source_revision:
                        raise ValueError('Debian inventory image revision does not match the Git source archive')
                    if args.debian_inventory and json.loads(args.debian_inventory.read_bytes()) != inventory:
                        raise ValueError('Debian inventory differs from the verified image')
                    print(f'Debian inventory: {len(inventory["binary_packages"])} binaries and '
                          f'{len(inventory["source_packages"])} exact source versions checked')
                    if args.app_sbom:
                        verify_sbom(args.app_sbom, inventory, json.loads(config), runtime_metadata, viewer_lock=viewer_lock)
                        print('App CycloneDX component inventory checked against the image')
        if args.mcp_image_tar:
            with tarfile.open(args.mcp_image_tar, 'r:*') as archive:
                runtime_metadata = {} if args.mcp_sbom else None
                mcp_inventory = verify_mcp_image(archive, expected_mcp, source_revision, runtime_metadata=runtime_metadata)
                if args.mcp_inventory and json.loads(args.mcp_inventory.read_bytes()) != mcp_inventory:
                    raise ValueError('MCP inventory differs from the verified image')
                if args.mcp_sbom:
                    verify_sbom(args.mcp_sbom, mcp_inventory, json.loads(image_config_bytes(archive)), runtime_metadata)
                    print('MCP CycloneDX component inventory checked against the image')
        if args.history_paths:
            verify_history(args.history_paths)
    except (ValueError, KeyError, OSError, tarfile.TarError, struct.error) as error:
        parser.exit(1, f'Release audit failed: {error}\n')
    except subprocess.CalledProcessError:
        parser.exit(1, 'Release audit failed: could not read the intended public Git repository\n')


if __name__ == '__main__':
    main()
