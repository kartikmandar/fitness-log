import gzip
import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path, PurePosixPath
from random import Random
from struct import pack
from unittest.mock import patch

import compose_upgrade
from tools.audit_release import (
    CATALOG, DPKG_STATUS, EXCLUDED_CATALOG_BLOBS, EXCLUDED_SNAPSHOTS, IMAGE_REVISION_LABEL,
    MCP_CPYTHON_NOTICE, MCP_CPYTHON_RELEASE_NOTICE, MCP_NOTICES, MCP_SITE, SNAPSHOTS,
    SUPERSEDED_REVIEWED_SNAPSHOT_BLOBS, debian_image_inventory, debian_packages, private_path, source_inventory,
    mcp_expected_files, mcp_image_tag, verify_extracted_source, verify_generated_catalog, verify_glb,
    verify_history, verify_image, verify_mcp_image, verify_mcp_wheel_sboms, verify_public_repo,
)
from tools.catalog_growth import EQUIPMENT_REVIEWS
from tools.import_catalog import CATALOG as CATALOG_FILE, PAGES, SNAPSHOT, SNAPSHOT_SHA256, build_catalog, render
from tools.feeel_credits import MANIFEST as FEEEL_CREDITS, credit_notice, load_credits, verify_credits
from tools.openexercisedb_lineage import (
    ATTRIBUTION_PATH, COMPATIBILITY_CREDITS_PATH, HISTORICAL_AUTHORS_PATH, RENAMED_CREDITS_PATH, ROOT,
    compare_compatibility_fixture, compatibility_author_notice, compatibility_credit_manifest, renamed_author_notice,
    verify_release_notices, verify_renamed_release_notice,
)
from tools.prepare_public_release import export_images, prepare_release, verify_exported_image, verify_portable_paths
from tools.release_sbom import OS_RELEASE, render_sbom, verify_sbom


DEBIAN_STATUS = b'''Package: library-demo
Status: install ok installed
Architecture: arm64
Source: upstream-demo (1:2.0+deb12u1)
Version: 1:2.0+deb12u1+b2
Description: installed library
 with a folded description

Package: data-demo
Status: hold ok installed
Architecture: all
Source: upstream-demo (1:2.0+deb12u1)
Version: 1:2.0+deb12u1

Package: removed-demo
Status: deinstall ok config-files
Architecture: arm64
Version: 1.0

Package: standalone
Status: install ok installed
Architecture: all
Version: 4.0-1
'''


def archive_bytes(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as archive:
        for name, data in entries.items():
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE if data is None else tarfile.REGTYPE
            member.size = len(data or b'')
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
    output.seek(0)
    return output


def image_archive(layers, **manifest_fields):
    entries = {f'layer{index}.tar': archive_bytes(entries).getvalue() for index, entries in enumerate(layers)}
    manifest = json.dumps([{'Layers': list(entries), **manifest_fields}]).encode()
    return archive_bytes(dict(entries, **{'manifest.json': manifest}))


class ReleaseAuditTest(unittest.TestCase):
    def test_release_enforces_the_served_size_of_each_glb(self):
        name = 'app/animations/fixture.glb'
        model = b'{"asset":{"version":"2.0","copyright":"Fitness Log contributors, MIT"}} '

        def glb(geometry):
            binary = pack('<I4s', len(geometry), b'BIN\0') + geometry
            header = pack('<4sIII4s', b'glTF', 2, 20 + len(model) + len(binary), len(model), b'JSON')
            return header + model + binary

        with tarfile.open(fileobj=archive_bytes({name: glb(bytes(180 * 1024))})) as source:
            verify_glb(source, name)
        with tarfile.open(fileobj=archive_bytes({name: glb(Random(42).randbytes(180 * 1024))})) as source:
            with self.assertRaisesRegex(ValueError, r'fixture\.glb.*serving gzip.*150 KiB'):
                verify_glb(source, name)

    def test_wger_history_credits_require_the_exact_retired_english_title(self):
        labels = {"oedb-11": "Exact English title", "oedb-12": "Changed form title", "oedb-14": "Missing record"}
        compatibility = [
            {"id": f"oedb-{id_}", "status": status, "frozen_wger_record": frozen}
            for id_, status, frozen in (
                (11, "deprecated", False), (12, "deprecated", False), (13, "merged", False),
                (14, "deprecated", False), (15, "merged", True),
            )
        ]
        bases = {id_: {"license": 2, "license_author": "Base author"} for id_ in (11, 12, 13)}
        translations = {
            11: (21, {"license": 1, "name": labels["oedb-11"], "license_author": "exact_author@example.test"}),
            12: (22, {"license": 2, "name": "Earlier different title", "license_author": "Other author"}),
        }
        rows = compare_compatibility_fixture(labels, compatibility, bases, translations, {1: "CC-BY-SA-3.0", 2: "CC-BY-SA-4.0"})
        self.assertEqual(compatibility_credit_manifest(rows)["credits"], [
            {"id": "oedb-11", "translation_id": 21, "author": "exact_author", "license": "CC-BY-SA-3.0"},
        ])
        self.assertTrue(rows[0]["base_has_named_author"])
        self.assertFalse(rows[1]["exact_english_title"])
        self.assertNotIn("english_translation_id", rows[2])
        self.assertFalse(rows[3]["has_wger_fixture"])
        self.assertEqual(len(rows), 4)

    def test_release_requires_the_pinned_wger_compatibility_credits_and_notice(self):
        attribution = (ROOT / ATTRIBUTION_PATH).read_bytes()
        historical = (ROOT / HISTORICAL_AUTHORS_PATH).read_bytes()
        compatibility = (ROOT / COMPATIBILITY_CREDITS_PATH).read_bytes()
        notice = (ROOT / "app/data/CATALOG-LICENSES.txt").read_bytes()
        verify_release_notices(attribution, historical, compatibility, notice)
        with self.assertRaisesRegex(ValueError, "Shipped wger compatibility title credits differs"):
            verify_release_notices(attribution, historical, compatibility + b"\n", notice)
        section = compatibility_author_notice(json.loads(compatibility)).encode("utf-8")
        with self.assertRaisesRegex(ValueError, "notice differs from the reviewed wger compatibility title credits"):
            verify_release_notices(attribution, historical, compatibility, notice.replace(section, b""))

    def test_release_requires_source_title_credits_for_renamed_records(self):
        renamed = (ROOT / RENAMED_CREDITS_PATH).read_bytes()
        notice = (ROOT / "app/data/CATALOG-LICENSES.txt").read_bytes()
        verify_renamed_release_notice(renamed, notice)
        with self.assertRaisesRegex(ValueError, "Shipped wger credits for renamed titles differs"):
            verify_renamed_release_notice(renamed + b"\n", notice)
        section = renamed_author_notice(json.loads(renamed)).encode("utf-8")
        with self.assertRaisesRegex(ValueError, "notice differs from the reviewed wger source-title credits"):
            verify_renamed_release_notice(renamed, notice.replace(section, b""))

    def test_feeel_notice_and_active_credit_metadata_must_match(self):
        data = FEEEL_CREDITS.read_bytes()
        credits = load_credits(data)
        notice = credit_notice(credits)
        rows = [{"id": id_, "source": {"id": id_.removeprefix("oedb-"), "license": "CC-BY-SA-4.0"},
                 "additional_attribution": credit} for id_, credit in credits.items()]
        verify_credits({"exercises": rows}, data, notice)
        altered = {**rows[0], "additional_attribution": {**rows[0]["additional_attribution"], "instructions": "Synthetic"}}
        with self.assertRaisesRegex(ValueError, "differ from the verified manifest"):
            verify_credits({"exercises": [altered, *rows[1:]]}, data, notice)
        with self.assertRaisesRegex(ValueError, "differ from the verified manifest"):
            verify_credits({"exercises": rows[1:]}, data, notice)
        with self.assertRaisesRegex(ValueError, "distinct active OpenExerciseDB primary"):
            verify_credits({"exercises": [{**rows[0], "source": {"id": "1", "license": "CC-BY-SA-4.0"}}, *rows[1:]]}, data, notice)
        with self.assertRaisesRegex(ValueError, "Catalog notice differs"):
            verify_credits({"exercises": rows}, data, notice.replace("Miroslav Mazel", "Incomplete credit"))

    def test_inventory_recognizes_private_artifacts_by_name(self):
        for name in ('app/journal.SQLite3-wal', '.env.local', 'clients/ios/profile.mobileprovision',
                     'app/exercise-audio/intro.aiff', 'health-export-01.csv', 'apple_health_export/export.xml',
                     'app/secrets/placeholder', 'app/signing.p12'):
            with self.subTest(name=name):
                self.assertTrue(private_path(PurePosixPath(name)))
        for name in ('app/health-store.py', 'docs/workout-csv.md', 'app/workout-export.js', 'app/exercise.gif'):
            with self.subTest(name=name):
                self.assertFalse(private_path(PurePosixPath(name)))

    def test_source_rejects_unknown_archive_and_credentials(self):
        for name, expected in (('tools/new-source.json.gz', 'Unreviewed compressed artifact'),
                               ('app/owner-password', 'Excluded release path'),
                               ('old-repository.bundle', 'Excluded release path'),
                               ('objects/snapshot.pack', 'Excluded release path'),
                               ('../escape', 'Unsafe archive path')):
            with self.subTest(name=name), tarfile.open(fileobj=archive_bytes({name: b''})) as source:
                with self.assertRaisesRegex(ValueError, expected):
                    source_inventory(source)

    def test_source_inventory_accepts_reduced_snapshot_and_excludes_retired_paths(self):
        path = f'tools/catalog-sources/{SNAPSHOT.name}'
        self.assertEqual(SNAPSHOTS[path], SNAPSHOT_SHA256)
        with tarfile.open(fileobj=archive_bytes({path: b''})) as source:
            self.assertEqual(source_inventory(source), {path})
        for name in EXCLUDED_SNAPSHOTS:
            with self.subTest(name=name), tarfile.open(fileobj=archive_bytes({f'tools/catalog-sources/{name}': b''})) as source:
                with self.assertRaisesRegex(ValueError, 'Unreviewed compressed artifact'):
                    source_inventory(source)

    def test_release_catalog_is_rebuilt_from_the_archived_inputs(self):
        def asset(path):
            return f'tools/catalog-sources/{path.name}'

        snapshot = SNAPSHOT.read_bytes()
        entries = {asset(SNAPSHOT): snapshot, CATALOG: CATALOG_FILE.read_bytes()}

        def collect(path):
            content = path.read_bytes()
            entries[asset(path)] = content
            return content

        catalog = build_catalog(gzip.decompress(snapshot), read_source=collect)
        with tarfile.open(fileobj=archive_bytes(entries)) as source:
            self.assertEqual(verify_generated_catalog(source), catalog)

        rows = catalog['exercises']
        first, second = rows[:2]
        changed_gear = {**first, 'equipment_group': 'full_gym' if first['equipment_group'] != 'full_gym' else 'bodyweight'}
        for label, changed in (
            ('duplicate row', {**catalog, 'exercises': [second, *rows[1:]]}),
            ('altered equipment group', {**catalog, 'exercises': [changed_gear, *rows[1:]]}),
            ('altered provenance', {**catalog, 'sources': {**catalog['sources'],
                'workoutdb': {**catalog['sources']['workoutdb'], 'license': 'CC0-1.0'}}}),
        ):
            with self.subTest(label=label), tarfile.open(fileobj=archive_bytes({**entries, CATALOG: render(changed).encode()})) as source:
                with self.assertRaisesRegex(ValueError, 'Generated catalog differs from the archived reviewed inputs'):
                    verify_generated_catalog(source)

        del entries[asset(EQUIPMENT_REVIEWS)]
        with tarfile.open(fileobj=archive_bytes(entries)) as source:
            with self.assertRaisesRegex(KeyError, EQUIPMENT_REVIEWS.name):
                verify_generated_catalog(source)

    def test_image_verifies_every_project_layer_and_an_empty_data_directory(self):
        name, content = 'app/example.js', b'public app bytes'
        expected = {name: sha256(content).hexdigest()}
        cases = [
            ([{'data': None, name: content}], None),
            ([{'data/owner-password': b''}, {name: content}], 'Excluded image path'),
            ([{'data/backup.bin': b''}, {'data/.wh.backup.bin': b'', name: content}], 'Unexpected file in image'),
            ([{name: b'other bytes'}, {name: content}], 'Image file differs from source'),
            ([{name: content}, {'.wh.app': b''}], 'removes files verified'),
            ([{'data': None}], 'Image omitted expected files'),
        ]
        for layers, error in cases:
            with self.subTest(layers=layers):
                with tarfile.open(fileobj=image_archive(layers)) as archive, redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify_image(archive, expected)
                    else:
                        verify_image(archive, expected)

    def test_debian_status_uses_final_visible_regular_file_from_image_layers(self):
        path = str(DPKG_STATUS)
        original = {path: DEBIAN_STATUS}
        replacement = DEBIAN_STATUS + b'\n'
        for layers, value, error in (
            ([original, {'data': None}], DEBIAN_STATUS, None),
            ([original, {path: replacement}], replacement, None),
            ([original, {'var/lib/dpkg/.wh.status': b''}], None, 'lacked a final Debian package database'),
            ([original, {'var/lib/.wh..wh..opq': b''}], None, 'lacked a final Debian package database'),
            ([original, {'var/lib/dpkg/.wh..wh..opq': b'', path: replacement}], replacement, None),
            ([original, {'var/lib/dpkg': b'non-directory'}], None, 'is not a directory'),
            ([original, {path: None}], None, 'Expected one regular Debian package database'),
        ):
            with self.subTest(error=error, layers=layers), tarfile.open(fileobj=image_archive(layers)) as archive, \
                    redirect_stdout(io.StringIO()):
                if error:
                    with self.assertRaisesRegex(ValueError, error):
                        verify_image(archive, {}, read_debian_status=True)
                else:
                    self.assertEqual(verify_image(archive, {}, read_debian_status=True), value)

    def test_debian_inventory_maps_exact_versions_and_deduplicates_sources(self):
        config = json.dumps({'os': 'linux', 'architecture': 'arm64', 'config': {
            'Labels': {IMAGE_REVISION_LABEL: 'e' * 40},
        }}).encode()
        inventory = debian_image_inventory(config, DEBIAN_STATUS)
        self.assertEqual(inventory['revision'], 'e' * 40)
        self.assertEqual(inventory['platform'], 'linux/arm64')
        self.assertEqual(inventory['image_config_digest'], 'sha256:' + sha256(config).hexdigest())
        self.assertEqual(inventory['dpkg_status_sha256'], sha256(DEBIAN_STATUS).hexdigest())
        self.assertEqual([row['package'] for row in inventory['binary_packages']], ['data-demo', 'library-demo', 'standalone'])
        self.assertEqual(inventory['binary_packages'][1], {
            'package': 'library-demo', 'architecture': 'arm64', 'version': '1:2.0+deb12u1+b2',
            'source': 'upstream-demo', 'source_version': '1:2.0+deb12u1',
        })
        self.assertEqual(inventory['source_packages'], [
            {'package': 'standalone', 'version': '4.0-1', 'snapshot_url': 'https://snapshot.debian.org/package/standalone/4.0-1/'},
            {'package': 'upstream-demo', 'version': '1:2.0+deb12u1',
             'snapshot_url': 'https://snapshot.debian.org/package/upstream-demo/1%3A2.0%2Bdeb12u1/'},
        ])

    def test_sbom_reads_only_runtime_metadata_visible_in_final_layers(self):
        site = 'usr/local/lib/python3.13/site-packages/'
        pip = site + 'pip-1.dist-info/METADATA'
        replaced = site + 'demo-1.dist-info/METADATA'
        current = b'Name: demo\nVersion: 2.0\n'
        distro = b'ID=debian\nVERSION_CODENAME=bookworm\n'
        layers = [{pip: b'Name: pip\nVersion: 1.0\n', replaced: b'old', OS_RELEASE: distro},
                  {site + '.wh..wh..opq': b'', replaced: current, 'data': None}]
        with tarfile.open(fileobj=image_archive(layers)) as archive, redirect_stdout(io.StringIO()):
            runtime = {}
            verify_image(archive, {}, runtime_metadata=runtime)
            self.assertEqual(runtime, {OS_RELEASE: distro, replaced: current})

    def test_sbom_binds_components_to_exact_config_and_rejects_modified_inventory(self):
        config = {'os': 'linux', 'architecture': 'arm64', 'config': {
            'Labels': {IMAGE_REVISION_LABEL: 'e' * 40}, 'Env': ['PYTHON_VERSION=3.13.18'],
        }}
        inventory = debian_image_inventory(json.dumps(config).encode(), DEBIAN_STATUS)
        prefix = 'usr/local/lib/python3.13/'
        site = prefix + 'site-packages/'
        runtime = {OS_RELEASE: b'ID=debian\nVERSION_CODENAME=bookworm\n', prefix + 'LICENSE.txt': b'CPython notice',
                   site + 'fixture.demo-2.dist-info/METADATA': b'Name: fixture.demo\nVersion: 2.0\n'}
        lock = {'packages': {'node_modules/three': {'version': '0.187.0'}}}
        output = render_sbom(inventory, config, runtime, viewer_lock=lock)
        bom = json.loads(output)
        root = bom['metadata']['component']
        self.assertIn({'name': 'fitnesslog:image-config-digest', 'value': inventory['image_config_digest']}, root['properties'])
        self.assertEqual(bom['compositions'], [{'aggregate': 'incomplete', 'assemblies': [root['bom-ref']]}])
        identifiers = [row['purl'] for row in bom['components']]
        self.assertEqual(identifiers, sorted([
            'pkg:deb/debian/data-demo@1:2.0%2Bdeb12u1?arch=all&distro=bookworm',
            'pkg:deb/debian/library-demo@1:2.0%2Bdeb12u1%2Bb2?arch=arm64&distro=bookworm',
            'pkg:deb/debian/standalone@4.0-1?arch=all&distro=bookworm', 'pkg:generic/cpython@3.13.18',
            'pkg:npm/three@0.187.0', 'pkg:pypi/fixture-demo@2.0',
        ]))
        self.assertEqual(render_sbom(inventory, config, dict(reversed(list(runtime.items()))), viewer_lock=lock), output)
        with tempfile.TemporaryDirectory() as output_dir:
            path = Path(output_dir) / 'fixture.cdx.json'
            path.write_bytes(output.encode())
            verify_sbom(path, inventory, config, runtime, viewer_lock=lock)
            path.write_bytes(output.replace('arch=arm64', 'arch=amd64').encode())
            with self.assertRaisesRegex(ValueError, 'CycloneDX inventory differs'):
                verify_sbom(path, inventory, config, runtime, viewer_lock=lock)

        mcp = {**inventory, 'python_packages': [{'name': 'fitness-log-mcp', 'version': '0.1.0'},
                                               {'name': 'mcp', 'version': '1.0.0'}]}
        bridge = json.loads(render_sbom(mcp, config, runtime))
        identifiers = {row['purl'] for row in bridge['components']}
        self.assertIn('pkg:generic/fitness-log-mcp@0.1.0', identifiers)
        self.assertIn('pkg:pypi/mcp@1.0.0', identifiers)
        self.assertNotIn('pkg:npm/three@0.187.0', identifiers)

        with self.assertRaisesRegex(ValueError, 'image runtime version'):
            render_sbom(inventory, config, {OS_RELEASE: runtime[OS_RELEASE]}, viewer_lock=lock)

    def test_debian_database_rejects_bad_fields_wrong_platform_and_duplicate_binaries(self):
        cases = (DEBIAN_STATUS.replace(b'Architecture: arm64', b'Architecture: amd64'),
                 DEBIAN_STATUS.replace(b'Source: upstream-demo', b'Source: ../../escape'),
                 DEBIAN_STATUS.replace(b'Package: library-demo', b'Package: library-demo\nPackage: injected'),
                 DEBIAN_STATUS.replace(b'Status: install ok installed', b'Status: invalid'),
                 DEBIAN_STATUS + b'\n' + DEBIAN_STATUS)
        for status in cases:
            with self.subTest(status=status), self.assertRaises(ValueError):
                debian_packages(status, 'arm64')

    def test_release_image_must_match_the_public_revision_platform_and_install_tag(self):
        tag, revision = 'fitness-log-local:verified-arm64', 'e' * 40
        content = b'public app bytes'
        layer = archive_bytes({'app/example.js': content, str(DPKG_STATUS): DEBIAN_STATUS}).getvalue()
        expected = {'app/example.js': sha256(content).hexdigest()}
        for arch, label, repo_tag, error in (
            ('arm64', revision, tag, None),
            ('amd64', revision, tag, 'platform or public revision'),
            ('arm64', 'f' * 40, tag, 'platform or public revision'),
            ('arm64', revision, 'wrong-tag', 'single image tagged'),
        ):
            with self.subTest(arch=arch, label=label, repo_tag=repo_tag):
                manifest = json.dumps([{'RepoTags': [repo_tag], 'Config': 'config.json', 'Layers': ['layer.tar']}]).encode()
                config = json.dumps({'os': 'linux', 'architecture': arch, 'config': {'Labels': {IMAGE_REVISION_LABEL: label}}}).encode()
                image = archive_bytes({'manifest.json': manifest, 'config.json': config, 'layer.tar': layer})
                with tarfile.open(fileobj=image) as archive, redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify_exported_image(archive, expected, 'linux/arm64', tag, revision)
                    else:
                        inventory = verify_exported_image(archive, expected, 'linux/arm64', tag, revision)
                        self.assertEqual(len(inventory['source_packages']), 2)

    def test_prebuilt_mcp_image_is_bound_to_source_lock_and_notices(self):
        revision = 'e' * 40
        uv_base = 'ghcr.io/astral-sh/uv:0.1@sha256:' + '1' * 64
        python_base = 'python:3.13.1-slim@sha256:' + '2' * 64
        reviewed = b'{"linux/arm64": {}}'
        source_bytes = archive_bytes({
            'clients/mcp/Dockerfile': f'FROM {uv_base} AS uv\nFROM {python_base} AS build\nFROM {python_base}\n'.encode(),
            'clients/mcp/LICENSE': b'Project MIT license',
            'clients/mcp/uv.lock': (b'[[package]]\nname="fitness-log-mcp"\nversion="0.1.0"\n'
                                    b'[[package]]\nname="pywin32"\nversion="1"\n'),
            'clients/mcp/notices/NOTICE.txt': b'Native component notice',
            'clients/mcp/notices/native-wheel-sboms.json': reviewed,
            'clients/mcp/notices/CPython-3.13.18-LICENSE.txt': b'Versioned CPython license',
            'clients/mcp/src/fitness_log_mcp/server.py': b'print("bridge source")',
        })
        with tarfile.open(fileobj=source_bytes) as archive:
            bridge = mcp_expected_files(archive)
        project = MCP_SITE + 'fitness_log_mcp/server.py'
        dist = MCP_SITE + 'fitness_log_mcp-0.1.0.dist-info/'
        wheel_notice = dist + 'licenses/LICENSE'
        contents = {
            str(DPKG_STATUS): DEBIAN_STATUS,
            project: b'print("bridge source")',
            MCP_NOTICES + 'LICENSE': b'Project MIT license',
            MCP_NOTICES + 'uv.lock': (b'[[package]]\nname="fitness-log-mcp"\nversion="0.1.0"\n'
                                      b'[[package]]\nname="pywin32"\nversion="1"\n'),
            MCP_NOTICES + 'NOTICE.txt': b'Native component notice',
            MCP_NOTICES + 'native-wheel-sboms.json': reviewed,
            MCP_CPYTHON_NOTICE: b'Versioned CPython license',
            MCP_CPYTHON_RELEASE_NOTICE: b'Versioned CPython license',
            dist + 'METADATA': (b'Name: fitness-log-mcp\nVersion: 0.1.0\nLicense-Expression: MIT\n'
                                b'License-File: LICENSE\n'),
            wheel_notice: b'Project MIT license',
        }
        tag = mcp_image_tag(revision, 'linux/arm64')
        owner = {'User': '10001:10001', 'Cmd': ['fitness-log-mcp-http', '--compose-network'],
                 'Labels': {IMAGE_REVISION_LABEL: revision}}

        def image(files, *, config=owner, layers=None):
            layer = archive_bytes(files).getvalue()
            names = ['layer.tar'] if layers is None else ['layer.tar', 'deleted.tar']
            config_bytes = json.dumps({'os': 'linux', 'architecture': 'arm64', 'config': config}).encode()
            manifest = [{'RepoTags': [tag], 'Config': 'config.json', 'Layers': names}]
            members = {'manifest.json': json.dumps(manifest).encode(), 'config.json': config_bytes, 'layer.tar': layer}
            if layers is not None:
                members['deleted.tar'] = archive_bytes(layers).getvalue()
            return archive_bytes(members)

        with tarfile.open(fileobj=image(contents)) as archive, redirect_stdout(io.StringIO()):
            audit = verify_mcp_image(archive, bridge, revision)
        self.assertEqual(audit['platform'], 'linux/arm64')
        self.assertEqual(audit['revision'], revision)
        self.assertEqual(audit['lock_sha256'], sha256(contents[MCP_NOTICES + 'uv.lock']).hexdigest())
        self.assertEqual(audit['additional_notices']['NOTICE.txt'], sha256(contents[MCP_NOTICES + 'NOTICE.txt']).hexdigest())
        self.assertEqual(audit['python_base_image'], python_base)
        self.assertEqual(audit['uv_build_image'], uv_base)
        self.assertEqual(audit['python_packages'], [{'name': 'fitness-log-mcp', 'version': '0.1.0', 'license': 'MIT',
                         'notices': {'LICENSE': sha256(contents[wheel_notice]).hexdigest()}, 'sboms': {}}])

        cases = (
            (image({**contents, project: b'unreviewed runtime'}), revision, 'source, lock or notice files differ'),
            (image({**contents, dist + 'sboms/new.cdx.json': b'{}'}), revision, 'Review the pinned MCP native wheel notices'),
            (image({**contents, MCP_CPYTHON_NOTICE: b'Other Python license'}), revision, 'source, lock or notice files differ'),
            (image(contents, layers={'opt/.wh.fitness-log-mcp': b''}), revision, 'layer removes part of the audited MCP'),
            (image({key: value for key, value in contents.items() if key != wheel_notice}), revision, 'lacks wheel license'),
            (image({**contents, 'root/secret.token': b'fixture'}, layers={'root/.wh.secret.token': b''}),
             revision, 'credential file'),
            (image({**contents, 'data/session.sqlite3': b'fixture'}), revision, 'Unexpected file in image'),
            (image(contents, config={**owner, 'Env': ['FITNESSLOG_AGENT_TOKEN=test-secret']}), revision, 'baked runtime'),
            (image(contents, config={**owner, 'User': '0'}), revision, 'nonroot'),
            (image(contents), 'f' * 40, 'platform, tag or public revision'),
        )
        for archive_bytes_value, source_revision, reason in cases:
            with self.subTest(reason=reason), tarfile.open(fileobj=archive_bytes_value) as archive, redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, reason):
                    verify_mcp_image(archive, bridge, source_revision)

    def test_mcp_reviewed_wheel_notices_reject_cross_architecture_or_version_changes(self):
        manifest = json.loads((ROOT / 'clients/mcp/notices/native-wheel-sboms.json').read_text())
        platform = 'linux/arm64'
        packages = [{'name': name, **details} for name, details in manifest[platform].items()]
        verify_mcp_wheel_sboms(packages, manifest, platform)
        with self.assertRaisesRegex(ValueError, 'cryptography, pydantic-core, rpds-py'):
            verify_mcp_wheel_sboms(packages, manifest, 'linux/amd64')
        changed = [{**item, 'version': '2.1.2'} if item['name'] == 'cffi' else item for item in packages]
        with self.assertRaisesRegex(ValueError, 'cffi'):
            verify_mcp_wheel_sboms(changed, manifest, platform)

    def test_prebuilt_mcp_requires_app_platform(self):
        with self.assertRaisesRegex(ValueError, 'require at least one app image platform'):
            prepare_release(ROOT, 'HEAD', ROOT, name='fixture contributor', email='fixture@example.invalid', with_mcp=True)

    def test_release_image_export_refuses_remote_engine_before_running_buildx(self):
        for endpoint in (b'ssh://remote\n', b'npipe:////remote/pipe/docker_engine\n'):
            with self.subTest(endpoint=endpoint), tempfile.TemporaryDirectory() as output, \
                    patch('tools.prepare_public_release.subprocess.check_output', side_effect=[b'test-context\n', endpoint]) as docker:
                workspace = Path(output)
                with self.assertRaisesRegex(ValueError, 'local Docker Engine context'):
                    export_images(workspace / 'source.tar', workspace, {}, 'e' * 40, ['linux/arm64'],
                                  source_timestamp='1704067200')
                self.assertEqual(docker.call_count, 2)
                self.assertEqual(docker.call_args.args[0][:3], ['docker', 'context', 'inspect'])

    def test_release_image_export_sets_timestamps_from_the_reviewed_source(self):
        for no_cache in (False, True):
            outputs = [b'test-context\n', b'unix:///tmp/test-engine.sock\n', b'Driver:\tdocker\n',
                       OSError('Stop at the Docker build invocation')]
            with self.subTest(no_cache=no_cache), tempfile.TemporaryDirectory() as output, \
                    patch('tools.prepare_public_release.subprocess.check_output', side_effect=outputs) as docker:
                workspace = Path(output)
                source = workspace / 'source.tar'
                source.write_bytes(archive_bytes({'Dockerfile': b'FROM scratch\n'}).getvalue())
                with self.assertRaisesRegex(OSError, 'Stop at the Docker build invocation'):
                    export_images(source, workspace, {}, 'e' * 40, ['linux/arm64'],
                                  source_timestamp='1704067200', no_cache=no_cache)
                command = docker.call_args.args[0]
                self.assertEqual('--no-cache' in command, no_cache)
                self.assertEqual(command[command.index('--build-arg') + 1], 'SOURCE_DATE_EPOCH=1704067200')
                self.assertIn('rewrite-timestamp=true', command[command.index('--output') + 1].split(','))

    @unittest.skipIf(os.name == 'nt', 'POSIX build context permissions')
    def test_docker_context_directory_modes_are_independent_of_umask(self):
        for mask in (0o022, 0o077):
            with self.subTest(mask=oct(mask)), tempfile.TemporaryDirectory() as output:
                workspace = Path(output)
                source = workspace / 'source.tar'
                with tarfile.open(source, 'w') as archive:
                    for part in ('app', 'app/data'):
                        directory = tarfile.TarInfo(part)
                        directory.type = tarfile.DIRTYPE
                        directory.mode = 0o775
                        archive.addfile(directory)
                previous = os.umask(mask)
                try:
                    outputs = [b'test-context\n', b'unix:///tmp/test-engine.sock\n', b'Driver:\tdocker\n',
                               OSError('Stop at the Docker build invocation')]
                    with patch('tools.prepare_public_release.subprocess.check_output', side_effect=outputs):
                        with self.assertRaisesRegex(OSError, 'Stop at the Docker build invocation'):
                            export_images(source, workspace, {}, 'e' * 40, ['linux/arm64'], source_timestamp='1704067200')
                finally:
                    os.umask(previous)
                self.assertEqual((workspace / 'build').stat().st_mode & 0o777, 0o700)
                for part in ('app', 'app/data'):
                    self.assertEqual((workspace / 'build' / part).stat().st_mode & 0o777, 0o755)

    def test_removed_runtime_file_still_fails_the_history_check(self):
        with tempfile.TemporaryDirectory() as output:
            paths = Path(output) / 'history'
            paths.write_bytes(b'\napp/index.html\0\napp/backup.sqlite3\0app/index.html\0')
            with self.assertRaisesRegex(ValueError, 'occurs in source history'):
                verify_history(paths)

    def test_development_history_can_contain_retired_catalog_snapshots(self):
        with tempfile.TemporaryDirectory() as output, redirect_stdout(io.StringIO()) as stdout:
            paths = Path(output) / 'history'
            paths.write_bytes(''.join(f'tools/catalog-sources/{name}\0' for name in EXCLUDED_SNAPSHOTS).encode())
            verify_history(paths)
            self.assertIn(f'{len(EXCLUDED_SNAPSHOTS)} unique paths checked', stdout.getvalue())

    def test_extracted_source_must_match_every_archived_path_and_file(self):
        entries = {'README.md': b'Reviewed source', 'app/animations/viewer.js': b'Reviewed viewer'}
        variants = (
            (entries, None),
            ({'README.md': entries['README.md']}, 'is missing app/animations/viewer.js'),
            ({**entries, 'app/animations/viewer.js': b'Altered viewer'}, 'differs from the archive'),
            ({**entries, 'app/extra.js': b'Extra artifact'}, 'Unexpected path'),
            ({'README.md': entries['README.md'], 'app/animations/Viewer.js': b'Reviewed viewer'}, 'Unexpected path'),
        )
        for files, error in variants:
            with self.subTest(files=list(files), error=error), tempfile.TemporaryDirectory() as output:
                extracted = Path(output)
                for name, data in files.items():
                    path = extracted / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                with tarfile.open(fileobj=archive_bytes(entries)) as archive, redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify_extracted_source(archive, extracted)
                    else:
                        verify_extracted_source(archive, extracted)

    def test_public_repo_must_match_reviewed_archive(self):
        with tempfile.TemporaryDirectory() as output, redirect_stdout(io.StringIO()):
            repo = Path(output)
            git = self.init_git_fixture(repo)
            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                verify_public_repo(archive, repo)
            with tarfile.open(fileobj=archive_bytes({'README.md': b'Other release\n'})) as archive:
                with self.assertRaisesRegex(ValueError, 'does not match the reviewed source archive'):
                    verify_public_repo(archive, repo)

    def test_source_upgrade_uses_its_checkout_with_ambient_git_repository_parameters(self):
        with tempfile.TemporaryDirectory() as output:
            root = Path(output)
            checkout, other = root / 'selected checkout', root / 'different repository'
            for repo in (checkout, other):
                repo.mkdir()
                git = self.init_git_fixture(repo)
                (repo / 'app').mkdir()
                for name in ('Dockerfile', 'compose.yaml', '.dockerignore', 'app/portable.py', 'app/manage.py'):
                    (repo / name).write_text(repo.name, encoding='utf-8')
                git('add', '--all')
                git('commit', '-qm', 'Upgrade fixture')

            expected = tuple(subprocess.check_output(
                ['git', '-C', checkout, 'rev-parse', 'HEAD^', 'HEAD'], text=True
            ).splitlines())
            with patch.object(compose_upgrade, 'ROOT', checkout), patch.dict(os.environ, {
                'GIT_DIR': str(other / '.git'),
                'GIT_WORK_TREE': str(other),
            }):
                commits = compose_upgrade.resolve_refs('HEAD^', 'HEAD')
                self.assertEqual(commits, expected)
                target = root / 'upgrade archive'
                compose_upgrade.checkout_archive(commits[1], target)
                self.assertEqual((target / 'Dockerfile').read_text(encoding='utf-8'), checkout.name)

    def test_release_bundle_excludes_private_history_and_worktree_changes(self):
        for object_format in ('sha1', 'sha256'):
            with self.subTest(object_format=object_format), tempfile.TemporaryDirectory() as output, redirect_stdout(io.StringIO()):
                root = Path(output)
                repo = root / 'Private source'
                repo.mkdir()
                git = self.init_git_fixture(repo, object_format=object_format)
                (repo / '.env').write_text('OWNER_PASSWORD=synthetic-secret\n', encoding='utf-8')
                git('add', '-f', '.env')
                git('commit', '-qm', 'Private example')
                private = git('rev-parse', 'HEAD').strip()
                git('tag', 'private-tag')
                git('rm', '-q', '.env')
                git('commit', '-qm', 'Reviewed files')
                (repo / 'README.md').write_text('Uncommitted change\n', encoding='utf-8')
                (repo / '.env').write_text('OWNER_PASSWORD=other-synthetic-secret\n', encoding='utf-8')
                identity = {'name': 'Public Author', 'email': 'public@example.invalid'}
                second = root / 'Reproducibility check'
                second.mkdir()
                # This small fixture runs the real path and Git-history audit without a second catalog fixture.
                with patch('tools.prepare_public_release.verify_source', side_effect=source_inventory):
                    with self.assertRaisesRegex(ValueError, 'Excluded release path'):
                        prepare_release(repo, 'private-tag', root, **identity)
                    self.assertEqual(list(root.glob('fitness-log-release-*')), [])
                    release, revision, public = prepare_release(repo, 'HEAD', root, **identity)
                    with self.assertRaises(FileExistsError):
                        prepare_release(repo, 'HEAD', root, **identity)
                    git('config', 'core.autocrlf', 'true')
                    git('config', 'core.eol', 'crlf')
                    git('config', 'tar.umask', '0777')
                    replay, _, _ = prepare_release(repo, 'HEAD', second, **identity)
                for artifact in release.iterdir():
                    self.assertEqual(artifact.read_bytes(), (replay / artifact.name).read_bytes())
                self.assertEqual(revision.encode(), git('rev-parse', 'HEAD').strip())
                with tarfile.open(release / 'fitness-log-source.tar.gz') as archive:
                    self.assertEqual(source_inventory(archive), {'README.md'})
                    self.assertEqual(archive.extractfile('README.md').read(), b'Reviewed release\n')
                    self.assertEqual(archive.pax_headers['comment'], public)
                bundle = release / 'fitness-log-public.bundle'
                listing = subprocess.check_output(['git', 'bundle', 'list-heads', bundle])
                self.assertIn(f'{public} refs/heads/main'.encode(), listing)
                self.assertNotIn(private, listing)
                self.assertNotIn(b'private-tag', listing)
                for entry in (release / 'SHA256SUMS').read_text(encoding='ascii').splitlines():
                    checksum, filename = entry.split('  ')
                    self.assertEqual(sha256((release / filename).read_bytes()).hexdigest(), checksum)

    def test_release_paths_reject_windows_reserved_names_and_case_collisions(self):
        for entries in ({'sections/AUX.txt': b''}, {r'dir\path': b''}, {'C:/test': b''},
                        {'name.': b''}, {'readme': b'', 'README': b''}):
            with self.subTest(entries=entries), tarfile.open(fileobj=archive_bytes(entries)) as archive:
                with self.assertRaisesRegex(ValueError, 'is not portable|collides'):
                    verify_portable_paths(archive)

    def test_public_repo_rejects_excluded_name_reachable_only_through_a_tag(self):
        for name in EXCLUDED_SNAPSHOTS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as output:
                repo = Path(output)
                git = self.init_git_fixture(repo)
                git('switch', '-c', 'old-catalog', '-q')
                (repo / name).write_bytes(b'synthetic archive')
                git('add', name)
                git('commit', '-qm', 'Historic catalog')
                git('tag', 'old-release')
                git('switch', 'main', '-q')
                git('branch', '-D', 'old-catalog')
                with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                    with self.assertRaisesRegex(ValueError, 'Excluded path occurs in source history'):
                        verify_public_repo(archive, repo)

    def test_public_repo_rejects_a_known_excluded_blob_under_another_name(self):
        for object_format in ('sha1', 'sha256'):
            with self.subTest(object_format=object_format), tempfile.TemporaryDirectory() as output:
                repo = Path(output)
                git = self.init_git_fixture(repo, object_format=object_format)
                (repo / 'historic-fixture.txt').write_bytes(b'synthetic excluded bytes')
                git('add', 'historic-fixture.txt')
                git('commit', '-qm', 'Historic fixture')
                blob = git('rev-parse', 'HEAD:historic-fixture.txt').strip()
                git('rm', '-q', 'historic-fixture.txt')
                git('commit', '-qm', 'Remove fixture')
                for name in EXCLUDED_SNAPSHOTS:
                    with (self.subTest(name=name), tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive,
                          patch.dict(EXCLUDED_SNAPSHOTS[name], {object_format: blob})):
                        with self.assertRaisesRegex(ValueError, f'Excluded catalog snapshot is reachable.*{name}'):
                            verify_public_repo(archive, repo)

    def test_public_repo_rejects_excluded_name_reachable_only_through_a_tree_tag(self):
        with tempfile.TemporaryDirectory() as output:
            repo = Path(output)
            git = self.init_git_fixture(repo)
            name = 'openbody.json.gz'
            (repo / name).write_bytes(b'synthetic archive')
            git('add', name)
            tree = git('write-tree').strip()
            git('tag', '-a', 'old-tree', '-m', 'Former source tree', tree)
            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                with self.assertRaisesRegex(ValueError, f'Excluded path occurs in source history: {name}'):
                    verify_public_repo(archive, repo)

    def test_public_repo_rejects_excluded_name_added_only_in_a_merge(self):
        with tempfile.TemporaryDirectory() as output:
            repo = Path(output)
            git = self.init_git_fixture(repo)
            git('switch', '-qc', 'feature')
            git('commit', '--allow-empty', '-qm', 'Branch work')
            git('switch', '-q', 'main')
            git('merge', '--no-ff', '--no-commit', 'feature')
            name = 'openbody.json.gz'
            (repo / name).write_bytes(b'synthetic archive')
            git('add', name)
            git('commit', '-qm', 'Merge with historic catalog')
            git('rm', '-q', name)
            git('commit', '-qm', 'Remove historic catalog')
            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                with self.assertRaisesRegex(ValueError, f'Excluded path occurs in source history: {name}'):
                    verify_public_repo(archive, repo)

    def test_public_repo_accepts_historical_ids_in_compatibility_fields(self):
        with tempfile.TemporaryDirectory() as output, redirect_stdout(io.StringIO()):
            repo = Path(output)
            git = self.init_git_fixture(repo)
            self.save_catalog(repo, git, self.catalog_with_compatibility(), 'Reviewed historic IDs')
            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                verify_public_repo(archive, repo)

    def test_public_repo_rejects_each_superseded_reviewed_snapshot_even_when_renamed(self):
        for object_format in ('sha1', 'sha256'):
            with self.subTest(object_format=object_format), tempfile.TemporaryDirectory() as output:
                repo = Path(output)
                git = self.init_git_fixture(repo, object_format=object_format)
                renamed = repo / 'historic-fixture.txt'
                blobs = {}
                for records in (903, 890, 881, 878, 863, 839):
                    renamed.write_text(f'Synthetic superseded snapshot with {records} records', encoding='utf-8')
                    blobs[records] = git('hash-object', '-w', renamed.name).strip()
                renamed.unlink()
                with patch.dict(SUPERSEDED_REVIEWED_SNAPSHOT_BLOBS, {object_format: set(blobs.values())}):
                    for records, blob in blobs.items():
                        with self.subTest(records=records):
                            git('tag', 'former-snapshot', blob)
                            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                                with self.assertRaisesRegex(ValueError, 'Superseded reviewed catalog snapshot is reachable'):
                                    verify_public_repo(archive, repo)
                            git('tag', '-d', 'former-snapshot')

    def test_public_repo_rejects_excluded_exercises_or_sources_in_a_historical_catalog(self):
        active_cases = (
            {'id': 'oedb-580'},
            {'id': 'oedb-999'},
            {'id': 'oedb-1754'},
            {'id': 'oedb-802'},
            {'id': 'oedb-984'},
            {'id': 'oedb-1830'},
            {'id': 'oedb-1204'},
            {'id': 'oedb-1752'},
            {'id': 'oedb-1753'},
            {'id': 'oedb-1935'},
            {'id': 'oedb-1216'},
            {'id': 'oedb-1737'},
            {'id': 'oedb-1793'},
            {'id': 'oedb-1800'},
            {'id': 'oedb-1938'},
            {'id': 'oedb-1939'},
            {'id': 'oedb-1943'},
            {'id': 'oedb-2484'},
            {'id': 'openactivity-lib-synthetic'},
            {'id': 'workoutdb-trx-suspension-t-fly-f9cea8c9a9'},
            {'id': 'fitnesslog-suspension-trainer-y-raise', 'source_aliases': [{'id': 'trx_suspension_y_fly'}]},
            {'id': 'fitnesslog-forearm-side-plank',
             'source_aliases': [{'url': f'{PAGES}exercise-search.html#exercise-2509'}]},
            {'id': 'oedb-1013', 'source_aliases': [{'url': f'{PAGES}exercise-search.html#exercise-1014'}]},
            {'id': 'fitnesslog-forearm-side-plank',
             'source': {'url': 'https://github.com/openworkoutsystem/open-activity-library'}},
        )
        for exercise in active_cases:
            with self.subTest(exercise=exercise), tempfile.TemporaryDirectory() as output:
                repo = Path(output)
                git = self.init_git_fixture(repo)
                git('switch', '-qc', 'historical-catalog')
                self.save_catalog(repo, git, {'exercises': [exercise]}, 'Excluded active exercise or source')
                git('tag', 'former-release')
                blob = git('rev-parse', f'HEAD:{CATALOG}').strip()
                git('tag', 'former-release-catalog-blob', blob)
                git('switch', '-q', 'main')
                git('branch', '-D', 'historical-catalog')
                self.save_catalog(repo, git, self.catalog_with_compatibility(), 'Reviewed historic IDs')

                with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                    with self.assertRaisesRegex(ValueError, 'Excluded active material occurs in a generated catalog'):
                        verify_public_repo(archive, repo)

    def test_public_repo_checks_catalogs_in_standalone_tagged_root_trees(self):
        with tempfile.TemporaryDirectory() as output:
            repo = Path(output)
            git = self.init_git_fixture(repo)
            catalog = repo / CATALOG
            catalog.parent.mkdir(parents=True)
            catalog.write_text('{"exercises":[{"id":"oedb-580"}]}', encoding='utf-8')
            git('add', CATALOG)
            tree = git('write-tree').strip()
            git('tag', '-a', 'former-tree', '-m', 'Historical root tree', tree)
            git('tag', 'former-subtree', git('rev-parse', tree + b':app').strip())
            self.save_catalog(repo, git, self.catalog_with_compatibility(), 'Reviewed historic IDs')

            with tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive:
                with self.assertRaisesRegex(ValueError, 'Excluded active material occurs in a generated catalog'):
                    verify_public_repo(archive, repo)

    def test_public_repo_rejects_known_old_generated_catalog_bytes_at_a_different_path(self):
        for object_format in ('sha1', 'sha256'):
            with self.subTest(object_format=object_format), tempfile.TemporaryDirectory() as output:
                repo = Path(output)
                git = self.init_git_fixture(repo, object_format=object_format)
                name = 'renamed.json'
                (repo / name).write_bytes(b'{"exercises":[{"id":"oedb-580"}]}')
                git('add', name)
                git('commit', '-qm', 'Retired active catalog under another name')
                blob = git('rev-parse', f'HEAD:{name}').strip()
                git('rm', '-q', name)
                git('commit', '-qm', 'Remove renamed catalog')
                with (tarfile.open(fileobj=io.BytesIO(git('archive', 'HEAD'))) as archive,
                      patch.dict(EXCLUDED_CATALOG_BLOBS, {object_format: {blob}})):
                    with self.assertRaisesRegex(ValueError, 'Excluded generated catalog blob is reachable'):
                        verify_public_repo(archive, repo)

    def test_public_repo_rejects_tracked_files_hidden_from_archive(self):
        with tempfile.TemporaryDirectory() as output:
            repo = Path(output)
            git = self.init_git_fixture(repo)
            approved = git('archive', 'HEAD')
            (repo / '.gitattributes').write_text('* export-ignore\nREADME.md -export-ignore\n', encoding='utf-8')
            (repo / 'additional.txt').write_text('Unaudited file\n', encoding='utf-8')
            git('add', '.gitattributes', 'additional.txt')
            git('commit', '-qm', 'Hide tracked file from archive')
            with tarfile.open(fileobj=io.BytesIO(approved)) as archive:
                with self.assertRaisesRegex(ValueError, 'does not match the reviewed source archive'):
                    verify_public_repo(archive, repo)

    def test_public_repo_archive_ignores_local_git_eol_and_umask_defaults(self):
        with tempfile.TemporaryDirectory() as output:
            repo = Path(output)
            git = self.init_git_fixture(repo)
            (repo / 'fixture.sh').write_bytes(b'#!/bin/sh\nexit 0\n')
            (repo / 'fixture.ps1').write_bytes(b'exit 0\n')
            (repo / '.gitattributes').write_bytes(b'fixture.ps1 text eol=crlf\n')
            git('add', 'fixture.sh', 'fixture.ps1', '.gitattributes')
            git('update-index', '--chmod=+x', 'fixture.sh')
            git('commit', '-qm', 'Add executable and explicitly CRLF scripts')
            approved = git('-c', 'core.eol=lf', '-c', 'tar.umask=0002', 'archive', 'HEAD')
            git('config', 'core.autocrlf', 'true')
            git('config', 'core.eol', 'crlf')
            git('config', 'tar.umask', '0777')
            with tarfile.open(fileobj=io.BytesIO(approved)) as archive:
                self.assertEqual(archive.extractfile('fixture.ps1').read(), b'exit 0\r\n')
                self.assertTrue(archive.getmember('fixture.sh').mode & 0o111)
                verify_public_repo(archive, repo)

    @staticmethod
    def catalog_with_compatibility():
        return {
            'exercises': [{'id': 'fitnesslog-forearm-side-plank'}, {'id': 'oedb-1102'}],
            'redirects': {'oedb-580': 'fitnesslog-forearm-side-plank', 'oedb-2509': 'fitnesslog-forearm-side-plank',
                          'oedb-999': 'oedb-1102'},
            'retired': {'oedb-655': 'Dumbbell Triceps Kickback', 'openactivity-lib-synthetic': 'Old exercise',
                        'oedb-1940': 'Diaphragmatic Breathing (Belly Breathing)'},
            'retired_tracking': {'oedb-655': {'tracking_type': 'weight_reps'}, 'oedb-1940': {'tracking_type': 'time'}},
        }

    @staticmethod
    def save_catalog(repo, git, catalog, message):
        (repo / CATALOG).parent.mkdir(parents=True, exist_ok=True)
        (repo / CATALOG).write_text(json.dumps(catalog), encoding='utf-8')
        git('add', CATALOG)
        git('commit', '-qm', message)

    @staticmethod
    def init_git_fixture(repo, *, object_format='sha1'):
        def git(*args):
            return subprocess.check_output([
                'git', '-C', repo, '-c', 'user.name=Fitness Log Test', '-c', 'user.email=fitness@example.test',
                '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false', '-c', 'core.autocrlf=false',
                '-c', f"core.hooksPath={repo / '.git' / 'fixture-hooks'}", *args,
            ])

        git('init', f'--object-format={object_format}', '-b', 'main', '-q')
        (repo / 'README.md').write_text('Reviewed release\n', encoding='utf-8', newline='\n')
        git('add', 'README.md')
        git('commit', '-qm', 'Reviewed release')
        return git
