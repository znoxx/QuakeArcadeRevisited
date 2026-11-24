#!/usr/bin/env python3

import sys
import argparse
import re

# Line spacing scaling factor
# (from Citizen iDP-3530 resolution to standard ESC/POS resolution)
LINESPACING_RATIO = 1.25

def translate_citizen_ascii_to_escpos(citizen_bytes: bytes, enable_cutter: bool = False, compress_newlines: bool = False) -> bytes:
    """
    Translates 7-bit ASCII printer command bytes from Citizen iDP-3530 to ESC/POS.
    Safely bypasses unmapped control sequences, normalizes line endings,
    optionally compresses excessive empty lines, and resets underline/bold statuses on every new line.
    """

    # --- COMPRESSION PREPROCESSING (OPTIONAL) ---
    if compress_newlines:
        # 1. Normalize all variations of line endings to a single LF (\x0A) for predictable regex matching.
        normalized = citizen_bytes.replace(b'\x0D\x0A', b'\x0A')
        # 2. Compress 3 or more consecutive newlines down to just 2 newlines (\x0A\x0A).
        working_bytes = re.sub(b'\x0A{3,}', b'\x0A\x0A', normalized)
    else:
        working_bytes = citizen_bytes
    # --------------------------------------------

    escpos_output = bytearray()

    # Initialize ESC/POS printer (ESC @)
    escpos_output.extend([0x1B, ord('@')])

    i = 0
    length = len(working_bytes)

    # Track linear states that must reset on a new line
    underline_active = False
    bold_active = False

    while i < length:
        byte = working_bytes[i]

        # 1. Process ESC control command prefix (0x1B)
        if byte == 0x1B:
            if i + 1 >= length:
                escpos_output.append(0x1B)
                i += 1
                continue

            cmd = working_bytes[i + 1]

            # ESC 'P' n : Citizen Cut command (0x00 = Full, 0x01 = Partial)
            if cmd == ord('P'):
                if i + 2 < length:
                    if enable_cutter:
                        n = working_bytes[i + 2]
                        # In ESC/POS: 66 = Partial Cut, 65 = Full Cut (Function B: GS V m n)
                        cut_type = 66 if n == 1 else 65
                        escpos_output.extend([0x1D, ord('V'), cut_type, 0])
                    i += 3  # Safely skip ESC, 'P', and parameter 'n'
                else:
                    i += 2

            # ESC 'i' : Citizen Full Paper Cut -> Maps to ESC/POS GS V 65 0
            elif cmd == ord('i'):
                if enable_cutter:
                    escpos_output.extend([0x1D, ord('V'), 65, 0])
                i += 2

            # ESC 'm' : Citizen Partial Paper Cut -> Maps to ESC/POS GS V 66 0
            elif cmd == ord('m'):
                if enable_cutter:
                    escpos_output.extend([0x1D, ord('V'), 66, 0])
                i += 2

            # ESC '!' n : Print mode selection (identical in both protocols)
            elif cmd == ord('!'):
                if i + 2 < length:
                    escpos_output.extend([0x1B, ord('!'), working_bytes[i + 2]])
                    i += 3
                else:
                    i += 2

            # ESC '2' : Set default line spacing
            elif cmd == ord('2'):
                escpos_output.extend([0x1B, ord('2')])
                i += 2

            # ESC '3' n : Set variable line spacing with scaling
            elif cmd == ord('3'):
                if i + 2 < length:
                    n = working_bytes[i + 2]
                    escpos_n = min(255, int(n * LINESPACING_RATIO))
                    escpos_output.extend([0x1B, ord('3'), escpos_n])
                    i += 3
                else:
                    i += 2

            else:
                # FIXED: Skip both the ESC prefix and the unknown command byte
                # to prevent printing the control byte as plain text.
                i += 2

        # 2. Citizen-specific single ASCII control characters

        # Citizen 0x13 (Red color) -> Map to ESC/POS UNDERLINE ON
        elif byte == 0x13:
            escpos_output.extend([0x1B, ord('-'), 1])
            underline_active = True
            i += 1

        # Citizen 0x12 (Black color) -> Map to ESC/POS UNDERLINE OFF
        elif byte == 0x12:
            escpos_output.extend([0x1B, ord('-'), 0])
            underline_active = False
            i += 1

        # Citizen 0x0E (SO / Double-width) -> Map to ESC/POS BOLD ON
        elif byte == 0x0E:
            escpos_output.extend([0x1B, ord('E'), 1])
            bold_active = True
            i += 1

        # Citizen 0x14 (DC4 / Cancel double-width) -> Map to ESC/POS BOLD OFF
        elif byte == 0x14:
            escpos_output.extend([0x1B, ord('E'), 0])
            bold_active = False
            i += 1

        # 3. Line ending normalization & State Resets

        # If compression is enabled, CRLF variations are already resolved.
        # If disabled, we check for a complete CRLF sequence here.
        elif byte == 0x0D:
            if not compress_newlines and i + 1 < length and working_bytes[i + 1] == 0x0A:
                escpos_output.append(0x0A)
                i += 2

                # Reset line-scoped styles for the new line if they were active
                if underline_active:
                    escpos_output.extend([0x1B, ord('-'), 0])
                    underline_active = False
                if bold_active:
                    escpos_output.extend([0x1B, ord('E'), 0])
                    bold_active = False
            else:
                escpos_output.append(0x0D)  # Preserve solitary carriage return
                i += 1

        elif byte == 0x0A:
            escpos_output.append(0x0A)
            i += 1

            # Reset line-scoped styles for the new line if they were active
            if underline_active:
                escpos_output.extend([0x1B, ord('-'), 0])
                underline_active = False
            if bold_active:
                escpos_output.extend([0x1B, ord('E'), 0])
                bold_active = False

        # 4. Pass regular printable ASCII text untouched
        else:
            escpos_output.append(byte)
            i += 1

    return bytes(escpos_output)


def main():
    parser = argparse.ArgumentParser(
        description="Stream-based translator from Citizen iDP-3530 binary code to ESC/POS format using stdin/stdout."
    )
    parser.add_argument(
        "--cutter",
        action="store_true",
        help="Enable translation and pass-through of paper cut commands."
    )
    parser.add_argument(
        "--compress-newlines",
        action="store_true",
        help="Compress 3 or more consecutive empty lines down to 2 empty lines."
    )
    args = parser.parse_args()

    try:
        citizen_data = sys.stdin.buffer.read()
        if not citizen_data:
            return

        escpos_data = translate_citizen_ascii_to_escpos(
            citizen_data,
            enable_cutter=args.cutter,
            compress_newlines=args.compress_newlines
        )
        sys.stdout.buffer.write(escpos_data)
        sys.stdout.buffer.flush()

    except Exception as e:
        # Log runtime errors to stderr to keep the binary stdout stream clean
        print(f"Error during translation: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
