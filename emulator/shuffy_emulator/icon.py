"""Shared artwork for the desktop app and Python window."""

from PIL import Image, ImageDraw


def artwork() -> Image.Image:
    i = Image.new("RGBA", (1024, 1024)); d = ImageDraw.Draw(i)
    d.rounded_rectangle((80, 230, 944, 794), 90, (251, 250, 247), (205, 201, 190), 10)
    d.rounded_rectangle((150, 400, 500, 620), 24, (12, 13, 15))
    for n, h in enumerate((60, 120, 90, 150, 70)): d.rectangle((200 + n * 54, 585 - h, 234 + n * 54, 585), (225, 240, 255))
    d.ellipse((580, 370, 860, 650), (239, 106, 31)); d.ellipse((700, 400, 740, 440), (251, 250, 247))
    return i


if __name__ == "__main__":
    import sys
    artwork().save(sys.argv[1])
