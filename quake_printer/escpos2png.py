#!/usr/bin/env python3
import sys
import argparse
import io
from PIL import Image, ImageDraw, ImageFont

def escpos_to_png_stream(escpos_bytes: bytes, font: str) -> bytes:
    """Parses standard ESC/POS bytes and renders a 1-bit monochrome canvas.

    Every new line (LF) resets text styling (bold and underline) to default.
    """
    # Virtual printer constants
    WIDTH = 384
    LINE_HEIGHT = 24
    CHAR_WIDTH = 12
    PADDING_LEFT = 10
    FONT_SIZE = 24

    # Load monospace font automatically from system or fallback to Pillow's default
    font_regular = None
    font_bold = None

    system_fonts = [
        "DejaVuSansMono.ttf",  # Linux (Ubuntu/Debian)
        "Courier New.ttf",  # Windows / macOS
        "LiberationMono-Regular.ttf",  # Alternative Linux mono
    ]

    if font:
        system_fonts = [font] + system_fonts

    for f_name in system_fonts:
        try:
            font_regular = ImageFont.truetype(f_name, FONT_SIZE)
            font_bold = ImageFont.truetype(f_name, FONT_SIZE)
            break
        except IOError:
            continue

    if font_regular is None:
        font_regular = ImageFont.load_default()
        font_bold = font_regular

    commands_to_draw = []
    current_line = []

    bold_active = False
    underline_active = False

    x_cursor = PADDING_LEFT
    y_cursor = 10

    i = 0
    length = len(escpos_bytes)

    # 1. First pass: parse stream and calculate canvas height
    while i < length:
        byte = escpos_bytes[i]

        # Process ESC control commands (0x1B)
        if byte == 0x1B:
            if i + 1 >= length:
                i += 1
                continue
            cmd = escpos_bytes[i + 1]

            # ESC @ (Initialize printer)
            if cmd == ord("@"):
                bold_active = False
                underline_active = False
                i += 2

            # ESC E n (Bold font style)
            elif cmd == ord("E") and i + 2 < length:
                bold_active = escpos_bytes[i + 2] == 1
                i += 3
            # ESC - n (Underline style)
            elif cmd == ord("-") and i + 2 < length:
                underline_active = escpos_bytes[i + 2] == 1
                i += 3
            # ESC ! n (Combined print modes)
            elif cmd == ord("!") and i + 2 < length:
                n = escpos_bytes[i + 2]
                bold_active = bool(n & 0x08)
                underline_active = bool(n & 0x80)
                i += 3
            else:
                # Safe fallback: skip only the 0x1B prefix
                i += 1

        # Process GS control commands (0x1D) -> For standard ESC/POS Cut
        elif byte == 0x1D:
            if i + 1 >= length:
                i += 1
                continue
            cmd = escpos_bytes[i + 1]

            # GS V m n (Function B) or GS V m (Function A)
            if cmd == ord("V") and i + 2 < length:
                cut_mode = escpos_bytes[i + 2]

                # Determine if it's Function B (uses an extra 'n' byte, e.g., 65 0)
                is_function_b = cut_mode in (65, 66)
                if is_function_b and i + 3 >= length:  # Fixed boundary check
                    i += 3
                    continue

                # Flush existing text line buffer before drawing the cut line
                if current_line:
                    commands_to_draw.append(("text", current_line))
                    current_line = []
                    y_cursor += LINE_HEIGHT
                    x_cursor = PADDING_LEFT

                # Check for Full Cut vs Partial Cut
                if cut_mode in (0, 65):
                    commands_to_draw.append(("cut_full", y_cursor))
                elif cut_mode in (1, 66):
                    commands_to_draw.append(("cut_partial", y_cursor))

                y_cursor += 15  # Padding below the cut line
                i += 4 if is_function_b else 3
            else:
                i += 1

        # Line feed (LF)
        elif byte == 0x0A:
            if current_line:
                commands_to_draw.append(("text", current_line))
                current_line = []

            y_cursor += LINE_HEIGHT
            x_cursor = PADDING_LEFT

            # CRITICAL FIX: Reset all active styles for the upcoming new line
            bold_active = False
            underline_active = False

            i += 1

        # Ignore CR
        elif byte == 0x0D:
            i += 1

        # Text characters (ASCII only)
        else:
            char = bytes([byte]).decode("ascii", errors="replace")
            current_line.append(
                {
                    "char": char,
                    "x": x_cursor,
                    "y": y_cursor,
                    "bold": bold_active,
                    "underline": underline_active,
                }
            )
            x_cursor += CHAR_WIDTH
            i += 1

    if current_line:
        commands_to_draw.append(("text", current_line))
        y_cursor += LINE_HEIGHT

    total_height = y_cursor + 20

    # 2. Second pass: render 1-bit monochrome canvas
    image = Image.new("1", (WIDTH, total_height), color=1)
    draw = ImageDraw.Draw(image)

    for cmd_type, data in commands_to_draw:
        if cmd_type == "text":
            for item in data:
                font = font_bold if item["bold"] else font_regular
                stroke_w = 1 if item["bold"] else 0

                draw.text(
                    (item["x"], item["y"]),
                    item["char"],
                    fill=0,
                    font=font,
                    stroke_width=stroke_w,
                    stroke_fill=0,
                )

                if item["underline"]:
                    line_y = item["y"] + LINE_HEIGHT 
                    draw.line(
                        [(item["x"], line_y), (item["x"] + CHAR_WIDTH, line_y)],
                        fill=0,
                        width=1,
                    )

        elif cmd_type == "cut_full":
            y = data
            for x in range(10, WIDTH - 10, 8):
                draw.line([(x, y), (x + 4, y)], fill=0, width=1)

        elif cmd_type == "cut_partial":
            y = data
            center_x = WIDTH // 2
            for x in range(10, center_x - 8, 8):
                draw.line([(x, y), (x + 4, y)], fill=0, width=1)
            for x in range(center_x + 8, WIDTH - 10, 8):
                draw.line([(x, y), (x + 4, y)], fill=0, width=1)

    # 3. Output 1-bit PNG binary data directly to stdout
    img_byte_arr = io.BytesIO()
    image.save(img_byte_arr, format="PNG")

    return img_byte_arr.getvalue()

def main():
    parser = argparse.ArgumentParser(description="Convert ASCII ESC/POS stream with ESC P cut to 1-bit PNG.")

    parser.add_argument(
        "-f", "--font",
        help="Use specific font file"
    )
    parser.add_argument(
        "-i", "--input",
        help="Path to the input binary ESC/POS file. If omitted, reads from stdin."
    )
    parser.add_argument(
        "-o", "--output",
        help="Path to output PNG file. If omitted, writes to stdout."
    )
    args = parser.parse_args()

    # Read binary data from file or fallback to stdin
    if args.input:
        try:
            with open(args.input, "rb") as f:
                escpos_data = f.read()
        except IOError as e:
            print(f"Error: Cannot read file {args.input} ({e})", file=sys.stderr)
            sys.exit(1)
    else:
        escpos_data = sys.stdin.buffer.read()

    if not escpos_data:
        return

    png_data=escpos_to_png_stream(escpos_data, args.font)

    if args.output:
        try:
            with open(args.output, "wb") as f:
              f.write(png_data)
        except IOError as e:
            print(f"Error: Cannot write file {args.output} ({e})", file=sys.stderr)
            sys.exit(1)
    else:
        sys.stdout.buffer.write(png_data)
        sys.stdout.buffer.flush()

if __name__ == "__main__":
    main()
