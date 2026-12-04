"""Prepare audited source, a clean Git bundle, and optional local Docker images."""

import argparse
import gzip
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
from unicodedata import normalize

if __package__:
    from .audit_release import (
        GIT_ARCHIVE, IMAGE_REVISION_LABEL, debian_image_inventory, image_config_bytes, mcp_expected_files, mcp_image_tag,
        read_member, safe_path, verify_image, verify_mcp_image, verify_public_repo, verify_source,
    )
    from .release_sbom import render_sbom
else:
    from audit_release import (
        GIT_ARCHIVE, IMAGE_REVISION_LABEL, debian_image_inventory, image_config_bytes, mcp_expected_files, mcp_image_tag,
        read_member, safe_path, verify_image, verify_mcp_image, verify_public_repo, verify_source,
    )
    from release_sbom import render_sbom


WINDOWS_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(?:\.|$)", re.IGNORECASE)
WINDOWS_INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f]')
IMAGE_PLATFORMS = ("linux/arm64", "linux/amd64")


def verify_portable_paths(archive):
    seen = set()
    for member in archive:
        path = safe_path(member)
        if any(WINDOWS_INVALID.search(part) or WINDOWS_RESERVED.match(part) or part.endswith((".", " "))
               for part in path.parts):
            raise ValueError(f"Release path is not portable: {path}")
        normalized = normalize("NFC", path.as_posix().casefold())
        if normalized in seen:
            raise ValueError(f"Release path collides on case-insensitive filesystems: {path}")
        seen.add(normalized)


def write_gzip(source, destination):
    with source.open("rb") as original, destination.open("wb") as target:
        with gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as writer:
            shutil.copyfileobj(original, writer)


def verify_exported_image(archive, expected, platform, tag, public_commit, *, runtime_metadata=None):
    manifest = json.loads(read_member(archive, "manifest.json"))
    if len(manifest) != 1 or manifest[0].get("RepoTags") != [tag]:
        raise ValueError(f"Expected a single image tagged {tag}.")
    config_bytes = read_member(archive, manifest[0]["Config"])
    config = json.loads(config_bytes)
    labels = config.get("config", {}).get("Labels") or {}
    if (f'{config.get("os")}/{config.get("architecture")}' != platform or
            labels.get(IMAGE_REVISION_LABEL) != public_commit):
        raise ValueError(f"Image platform or public revision does not match {tag}.")
    status = verify_image(archive, expected, read_debian_status=True, runtime_metadata=runtime_metadata)
    return debian_image_inventory(config_bytes, status)


def export_images(source, workspace, expected, public_commit, platforms, *, source_timestamp, with_mcp=False, no_cache=False):
    builder_state = workspace / "buildx-state"
    builder_state.mkdir()
    env = {**os.environ, "BUILDX_CONFIG": str(builder_state), "LC_ALL": "C"}

    def docker(*args):
        return subprocess.check_output(["docker", *args], cwd=workspace, env=env, stderr=subprocess.PIPE).decode().strip()

    context = docker("context", "show")
    endpoint = docker("context", "inspect", "--format", "{{ .Endpoints.docker.Host }}", context)
    if not endpoint.startswith("unix://") and not endpoint.casefold().startswith("npipe:////./pipe/"):
        raise ValueError("Build offline install images with a local Docker Engine context.")
    builder = docker("--context", context, "buildx", "inspect", context)
    if not re.search(r"^Driver:\s+docker\s*$", builder, re.MULTILINE):
        raise ValueError("Choose a local Docker context with its built-in Buildx builder.")
    build_root = workspace / "build"
    build_root.mkdir(mode=0o700)
    with tarfile.open(source) as archive:
        if with_mcp:
            expected_mcp = mcp_expected_files(archive)
        archive.extractall(build_root, filter="data")
        # tarfile's data filter leaves directory permissions to the caller's umask.
        for member in archive.getmembers():
            if member.isdir():
                (build_root / member.name).chmod(member.mode & 0o755)

    def build(tag, platform, filename, build_context):
        cache_options = ("--no-cache",) if no_cache else ()
        docker("--context", context, "buildx", "build", "--builder", context, "--quiet",
               *cache_options,
               "--platform", platform, "--provenance=false", "--sbom=false",
               "--build-arg", f"SOURCE_DATE_EPOCH={source_timestamp}",
               "--label", f"{IMAGE_REVISION_LABEL}={public_commit}",
               "--output", f"type=docker,name={tag},dest={filename},rewrite-timestamp=true", build_context)

    def emit(raw, override, inventory_path, inventory, sbom_path, sbom, *, service, tag, platform):
        compressed = workspace / (raw.name + ".gz")
        write_gzip(raw, compressed)
        raw.unlink()
        override.write_text(f"services:\n  {service}:\n    build: !reset null\n    image: {tag}\n"
                            f"    platform: {platform}\n    pull_policy: never\n", encoding="ascii", newline="\n")
        inventory_path.write_text(json.dumps(inventory, indent=2) + "\n", encoding="ascii", newline="\n")
        sbom_path.write_text(sbom, encoding="ascii", newline="\n")
        return compressed, override, inventory_path, sbom_path

    files = []
    for platform in dict.fromkeys(platforms):
        architecture = platform.split("/")[1]
        tag = f"fitness-log-local:{public_commit[:12]}-{architecture}"
        raw = workspace / f"fitness-log-image-{architecture}.tar"
        build(tag, platform, raw.name, "build")
        with tarfile.open(raw) as image:
            runtime_metadata = {}
            inventory = verify_exported_image(image, expected, platform, tag, public_commit, runtime_metadata=runtime_metadata)
            config = json.loads(image_config_bytes(image))
            viewer_lock = json.loads((build_root / 'tools/motion/package-lock.json').read_bytes())
            sbom = render_sbom(inventory, config, runtime_metadata, viewer_lock=viewer_lock)
        files.extend(emit(raw, workspace / f"compose.{architecture}.yaml", workspace / f"debian-packages.{architecture}.json",
                          inventory, workspace / f"fitness-log-sbom.{architecture}.cdx.json", sbom,
                          service="app", tag=tag, platform=platform))
        if with_mcp:
            bridge_tag = mcp_image_tag(public_commit, platform)
            bridge = workspace / f"fitness-log-mcp-image-{architecture}.tar"
            build(bridge_tag, platform, bridge.name, "build/clients/mcp")
            with tarfile.open(bridge) as image:
                runtime_metadata = {}
                inventory = verify_mcp_image(image, expected_mcp, public_commit, runtime_metadata=runtime_metadata)
                config = json.loads(image_config_bytes(image))
                sbom = render_sbom(inventory, config, runtime_metadata)
            if inventory["platform"] != platform:
                raise ValueError(f"MCP image platform does not match {bridge_tag}.")
            files.extend(emit(bridge, workspace / f"compose.mcp.{architecture}.yaml",
                              workspace / f"mcp-packages.{architecture}.json", inventory,
                              workspace / f"fitness-log-mcp-sbom.{architecture}.cdx.json", sbom,
                              service="mcp", tag=bridge_tag, platform=platform))
    return files


def prepare_release(repository, ref, destination, *, name, email, platforms=(), with_mcp=False, no_cache=False):
    if with_mcp and not platforms:
        raise ValueError('Prebuilt MCP bridges require at least one app image platform.')
    if platforms and not hasattr(tarfile, "data_filter"):
        raise ValueError("The --image option requires Python with tarfile.data_filter. "
                         "Use Python 3.12 or later, or a patched Python 3.11.")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")

    def git(directory, *args, **kwargs):
        return subprocess.run(["git", "--no-replace-objects", "-c", "protocol.allow=never",
                               "-C", str(directory), *args], env=env, stdout=kwargs.pop("stdout", subprocess.PIPE),
                              stderr=subprocess.PIPE, check=True, **kwargs).stdout

    if not name.strip() or not email.strip() or any(char in name + email for char in "\r\n<>"):
        raise ValueError("Enter a single-line public commit name and email.")
    revision = git(repository, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()
    tree = git(repository, "rev-parse", f"{revision}^{{tree}}").decode().strip()
    timestamp = git(repository, "show", "-s", "--format=%ct", revision).decode().strip()
    algorithm = git(repository, "rev-parse", "--show-object-format").decode().strip()
    output = destination / f"fitness-log-release-{revision[:12]}"
    if output.exists():
        raise FileExistsError(f"Release folder already exists: {output}")

    with tempfile.TemporaryDirectory(prefix=".fitness-log-release-", dir=destination) as temporary:
        workspace = Path(temporary)
        source = workspace / "source.tar"
        git(repository, *GIT_ARCHIVE, f"--output={source}", revision)
        with tarfile.open(source) as archive:
            verify_portable_paths(archive)
            expected_image = verify_source(archive)

        builder = workspace / "public.git"
        git(workspace, "init", "--bare", "--template=", "--initial-branch=main", f"--object-format={algorithm}", str(builder))
        # A tree and its descendants contain the selected files but no commits or tags.
        objects = git(repository, "rev-list", "--objects", "--no-object-names", tree)
        pack = workspace / "tree.pack"
        with pack.open("wb") as packed:
            git(repository, "pack-objects", "--stdout", "--threads=1", "--window=0", "--no-reuse-object",
                input=objects, stdout=packed)
        with pack.open("rb") as packed:
            git(builder, "index-pack", "--stdin", stdin=packed)
        date = f"{timestamp} +0000"
        env.update(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=date,
                   GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email, GIT_COMMITTER_DATE=date)
        public_commit = git(builder, "-c", "commit.gpgsign=false", "commit-tree", tree,
                            "-m", "Initial Fitness Log source release").decode().strip()
        git(builder, "update-ref", "refs/heads/main", public_commit)
        bundle = workspace / "fitness-log-public.bundle"
        git(builder, "-c", "pack.threads=1", "-c", "pack.window=0", "bundle", "create", str(bundle), "refs/heads/main", "HEAD")

        clone = workspace / "verified-clone"
        git(workspace, "-c", "protocol.file.allow=always", "clone", "--no-checkout", "--template=", str(bundle), str(clone))
        if git(clone, "rev-list", "--all", "--count").strip() != b"1":
            raise ValueError("The public bundle must have exactly one root commit.")
        reachable = set(git(clone, "rev-list", "--all", "--objects", "--no-object-names").splitlines())
        packed = set(git(clone, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").splitlines())
        if packed != reachable:
            raise ValueError("The public bundle contains objects outside its single release tree.")
        with tarfile.open(source) as archive:
            verify_public_repo(archive, clone, env=env)

        # A Git tar embeds its commit ID in a PAX header. Export the verified public root.
        git(clone, *GIT_ARCHIVE, f"--output={source}", "HEAD")
        compressed = workspace / "fitness-log-source.tar.gz"
        write_gzip(source, compressed)
        artifacts = [compressed, bundle]
        if platforms:
            artifacts.extend(export_images(source, workspace, expected_image, public_commit, platforms,
                                           source_timestamp=timestamp, with_mcp=with_mcp, no_cache=no_cache))
        checksums = workspace / "SHA256SUMS"
        with checksums.open("w", encoding="ascii", newline="\n") as manifest:
            for artifact in artifacts:
                with artifact.open("rb") as contents:
                    manifest.write(f"{file_digest(contents, 'sha256').hexdigest()}  {artifact.name}\n")

        output.mkdir(mode=0o700)
        try:
            for artifact in (*artifacts, checksums):
                artifact.rename(output / artifact.name)
        except OSError:
            shutil.rmtree(output)
            raise
    return output, revision, public_commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Existing directory for the new release folder")
    parser.add_argument("--ref", default="HEAD", help="Committed Git revision to package")
    parser.add_argument("--author-name", default="Fitness Log contributors")
    parser.add_argument("--author-email", default="release@fitness-log.invalid")
    parser.add_argument("--image", action="append", default=[], choices=IMAGE_PLATFORMS,
                        help="Include an audited Docker image for this platform. May be repeated.")
    parser.add_argument("--with-mcp", action="store_true", help="Also package an audited MCP bridge for each app image platform.")
    parser.add_argument("--no-cache", action="store_true", help="Rebuild image stages without using the Docker build cache.")
    args = parser.parse_args()
    try:
        output, revision, public_commit = prepare_release(
            Path(__file__).resolve().parents[1], args.ref, args.destination.resolve(strict=True),
            name=args.author_name, email=args.author_email, platforms=args.image, with_mcp=args.with_mcp,
            no_cache=args.no_cache,
        )
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"Release preparation failed: {error}\n")
    except subprocess.CalledProcessError:
        parser.exit(1, "Release preparation failed: Git or Docker could not prepare the requested package.\n")
    print(f"Source revision: {revision}\nPublic root: {public_commit}\nRelease folder: {output}")


if __name__ == "__main__":
    main()
