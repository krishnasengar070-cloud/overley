# Python | Telegram bot | Python 3.11+ | Pillow and FFmpeg
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from media import GAP_RATIO, GLASS_WIDTH, MediaError, make_rim, run


def read_still(path):
    try:
        with Image.open(path) as src:
            if src.width * src.height > 40_000_000:
                raise MediaError("Please send an image under 40 megapixels.")
            if getattr(src, "is_animated", False):
                raise MediaError("Please send a still image for this layout.")
            image = ImageOps.exif_transpose(src).convert("RGBA")
            background = Image.new("RGB", image.size, "black")
            background.paste(image, mask=image.getchannel("A"))
            return background
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise MediaError("Could not open that image. Try a JPEG, PNG or WebP file.") from exc


def fit(image, width, height):
    scale = min(width / image.width, height / image.height)
    size = tuple(max(1, round(side * scale)) for side in image.size)
    return image.resize(size, Image.Resampling.LANCZOS)


def draw_watermark(canvas, name, output_width):
    draw = ImageDraw.Draw(canvas)
    size = max(1, min(round(output_width * 0.024), canvas.height // 3))
    for font_name in ("DejaVuSans.ttf", "segoeui.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(font_name, size)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default(size=size)
    width = draw.textlength(name, font=font)
    if width > canvas.width * 0.9:
        font = font.font_variant(size=max(1, int(size * canvas.width * 0.9 / width)))
    draw.text((canvas.width // 2, canvas.height - max(1, round(min(canvas.size) * 0.032))),
              name, font=font, anchor="mb", fill="#cccccc", stroke_width=max(1, round(size * 0.06)), stroke_fill="black")


def remove_printed_rim(image):
    # A neon outline on a dark banner has a bright continuous edge on all
    # four sides and a dark strip immediately inside. Leave other art intact.
    w, h = image.size
    limit = min(w, h) // 25
    cuts = []
    for side in range(4):
        length = w if side < 2 else h
        for depth in range(limit):
            values = []
            for i in range(1, 20):
                pos = i * length // 20
                xy = ((pos, depth), (pos, h-1-depth), (depth, pos), (w-1-depth, pos))[side]
                values.append(max(image.getpixel(xy)))
            values.sort()
            if depth == 0 and values[2] < 160:
                return image
            if values[-3] < 30:
                cuts.append(depth)
                break
        else:
            return image
    top, bottom, left, right = cuts
    return image.crop((left, top, w-right, h-bottom))


def glass_panel(photo, inset):
    frame_size = (photo.width + 2 * inset, photo.height + 2 * inset)
    reflection = photo.resize(frame_size, Image.Resampling.LANCZOS).convert("RGBA")
    reflection.paste(photo, (inset, inset))
    rim = io.BytesIO()
    make_rim(frame_size, max(1, round(inset * GLASS_WIDTH / (GLASS_WIDTH + GAP_RATIO))),
             inset, inset + max(1, round(min(photo.size) * 0.024)), rim)
    rim.seek(0)
    with Image.open(rim) as overlay:
        reflection.alpha_composite(overlay)
    return reflection


def render_image_post(source, header, watermark, output):
    main = read_still(source)
    banner = read_still(header)
    # Match the reference's portrait canvas, keeping both complete images in view.
    width = min(2160, max(1080, main.width, banner.width))
    width = ((width + 17) // 18) * 18
    height = width * 16 // 9
    canvas = Image.new("RGB", (width, height), "black")
    panel = round(width * 0.84)
    gap = round(width * 0.055)
    header_panel = fit(remove_printed_rim(banner), panel, round(height * 0.22))
    rounded = Image.new("L", header_panel.size)
    ImageDraw.Draw(rounded).rounded_rectangle((0, 0, header_panel.width-1, header_panel.height-1),
                                               radius=round(min(header_panel.size) * 0.024), fill=255)
    main_width = round(header_panel.width * 0.95)
    inset = max(1, round(main_width * (GLASS_WIDTH + GAP_RATIO)))
    photo = fit(main, main_width - 2 * inset, round(height * 0.80) - header_panel.height - gap - 2 * inset)
    main_panel = glass_panel(photo, inset)
    if watermark:
        draw_watermark(photo, watermark, width)
        mask = Image.new("L", photo.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, photo.width-1, photo.height-1),
                                               radius=max(1, round(min(photo.size) * 0.024)), fill=255)
        main_panel.paste(photo, (inset, inset), mask)
    top = (height - header_panel.height - gap - main_panel.height) // 2
    canvas.paste(header_panel, ((width - header_panel.width) // 2, top), rounded)
    canvas.paste(main_panel, ((width - main_panel.width) // 2, top + header_panel.height + gap))
    still = Path(output).with_suffix(".png")
    canvas.save(still)
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-framerate", "1", "-i", str(still),
         "-vf", "tpad=stop_mode=clone:stop_duration=12,fps=24", "-frames:v", "288",
         "-an", "-map_metadata", "-1", "-c:v", "libx264", "-preset", "veryfast",
         "-tune", "stillimage", "-crf", "15", "-threads", "2", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(output)])
