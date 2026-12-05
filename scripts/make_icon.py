"""Draw a simple bridge icon using only the standard library."""
from pathlib import Path
import struct
import zlib


def create_icon():
    size = 64
    pixels = bytearray()
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            rounded = (max(10-x, 0, x-53)**2 + max(10-y, 0, y-53)**2) <= 100
            rail = 15 <= x <= 49 and 24 <= y <= 29
            support = (17 <= x <= 22 or 42 <= x <= 47) and 29 <= y <= 46
            arch = 23 <= x <= 41 and 29 <= y <= 37 and ((x-32)**2 + (y-37)**2) >= 81
            pixels.extend((246, 243, 235, 255) if rail or support or arch else (20, 63, 54, 255) if rounded else (0, 0, 0, 0))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)

    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')
    ico = struct.pack('<HHH', 0, 1, 1) + struct.pack('<BBBBHHII', size, size, 0, 0, 1, 32, len(png), 22) + png
    target = Path(__file__).resolve().parents[1] / 'assets' / 'puente.ico'
    target.parent.mkdir(exist_ok=True)
    if not target.exists() or target.read_bytes() != ico:
        target.write_bytes(ico)


if __name__ == '__main__':
    create_icon()
