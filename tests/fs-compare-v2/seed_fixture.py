"""Small host fixtures, not bootable SD images or generated product seeds."""

import base64
import json


UUID_LUKS = "11111111-1111-1111-1111-111111111111"
UUID_BTRFS = "22222222-2222-2222-2222-222222222222"
PIN_RECOVERY = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def fields():
    partitions = [dict(node=f"/dev/mmcblk0p{n}", start=n, size=4 if n == 4 else 1, type="83") for n in range(1, 8)]
    return dict(kernel="test-kernel\n", luks_uuid=UUID_LUKS + "\n",
                luks_dump="Version: 2\nLabel: ready\n",
                luks_json=json.dumps(dict(keyslots={"0": {}, "1": {}})),
                btrfs_super=f"fsid {UUID_BTRFS}\ncsum_type 1 (xxhash64)\n",
                btrfs_usage="Data,DUP: Size:1\nMetadata,DUP: Size:1\n",
                mounts="/dev/mapper/msd-data /data btrfs rw,noatime,nodev,nosuid,compress=zstd:3 0 0\n",
                image_version="123\n", floor="format=1\nversion=123\n", boot="slot=A\ntryboot=0\n",
                primary="A\n", pending="", slot_A="good\n", slot_B="bad\n", bootstate="",
                partitions=json.dumps(dict(partitiontable=dict(sectorsize=512, unit="sectors", label="dos", id="0x12345678",
                                                               partitions=partitions))),
                rootfs_A="a" * 64 + "  /dev/mmcblk0p5\n",
                rootfs_B="b" * 64 + "  /dev/mmcblk0p6\n")


def frames(nonce, data=None):
    data = fields() if data is None else data
    prefix = f"msd.seed: {nonce} "
    rows = [prefix + "begin"]
    rows += [prefix + name + " " + base64.b64encode(value.encode()).decode() for name, value in data.items()]
    rows.append(prefix + "end")
    return ("\n" + "\n".join(rows) + "\n").encode()
