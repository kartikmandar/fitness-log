"""Read exact image IDs from prebuilt Compose release archives."""

from hashlib import sha256
import json
import re
import tarfile


REVISION_LABEL = "org.opencontainers.image.revision"


def image_archive_ids(path, tag, platform, revision):
    """Return IDs Docker's classic and containerd stores can report for this package."""
    with tarfile.open(path) as archive:
        def metadata(name):
            member = archive.getmember(name)
            if not member.isfile() or not 0 < member.size <= 1024 * 1024:
                raise ValueError(f"Invalid image archive metadata: {name}")
            with archive.extractfile(member) as content:
                data = content.read()
            return json.loads(data), "sha256:" + sha256(data).hexdigest()

        manifest, _ = metadata("manifest.json")
        image, = manifest
        if image.get("RepoTags") != [tag]:
            raise ValueError("The adjacent image archive does not carry the generated package tag.")
        config, config_id = metadata(image["Config"])
        if (f'{config.get("os")}/{config.get("architecture")}' != platform or
                (config.get("config", {}).get("Labels") or {}).get(REVISION_LABEL) != revision):
            raise ValueError("The adjacent image archive does not match the loaded platform and public revision.")
        try:
            index, index_id = metadata("index.json")
        except KeyError:
            return {config_id}
        descriptor, = index["manifests"]
        descriptor_id = descriptor["digest"]
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", descriptor_id):
            raise ValueError("The adjacent image archive has an invalid manifest digest.")
        oci, oci_id = metadata("blobs/" + descriptor_id.replace(":", "/", 1))
        if oci_id != descriptor_id or oci["config"]["digest"] != config_id:
            raise ValueError("The adjacent image archive has inconsistent image metadata.")
        return {config_id, index_id, descriptor_id}
