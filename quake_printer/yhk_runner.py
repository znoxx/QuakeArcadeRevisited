#!/usr/bin/env python3

import sys
import socket
import time
import logging
import argparse
import re

# Configure logging for console output
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("printer_runner")

try:
    from citi2escpos import translate_citizen_ascii_to_escpos
    from escpos2png import escpos_to_png_stream
except ImportError as e:
    logger.error(f"Import error: {e}. Make sure citi2escpos.py and escpos2png.py are in the same folder.")
    sys.exit(1)

def main():
    parser = argparse.ArgumentParser(description="Stream Citizen printer output to YHK printer.")
    parser.add_argument(
        "--font",
        type=str,
        default=None,
        help="Optional path to a TrueType font file (e.g., font.ttf)"
    )

    parser.add_argument(
        "--fifo",
        type=str,
        default="/tmp/quake_pipe",
        help="Specifies fifo buffer, created by mkfifo previously"
    )

    parser.add_argument(
        "--yhk_socket",
        type=str,
        default="/tmp/yhk_printer.sock",
        help="Specifies UNIX domain socket for YHK printer"
    )

    parser.add_argument(
        "--dump",
        type=str,
        help="Dump received data to file (appended)"
    )

    parser.add_argument(
        "--compress-newlines",
        action="store_true",
        help="Compress 3 or more consecutive empty lines down to 2 empty lines."
    )


    args = parser.parse_args()

    if args.font:
        logger.info(f"Using custom font: {args.font}")

    logger.info(f"Printer runner started. Waiting for data from {args.fifo}...")

    while True:
        try:
            # Open FIFO directly. Python will block execution on this line
            # until a command (e.g., cat) writes data to it.
            with open(args.fifo, 'rb') as fifo:
                citizen_bytes = fifo.read()

            # If data is empty (the writer closed the stream without sending anything)
            if not citizen_bytes:
                time.sleep(0.1)
                continue


           #save dump to file if specified

            try:
                if args.dump:
                    with open(args.dump, 'ab') as dump_file:
                        dump_file.write(citizen_bytes)
                        logger.info(f"Successfully appended {len(citizen_bytes)} bytes to {args.dump}")
            except OSError as e:
                logger.error(f"Failed to append data to {args.dump}: {e}")

            # Regular expression to match delimiters in the raw citizen byte string:
            # \x1b\x50\x01\x0a OR \x1b\x50\x00\x0a
            # Capturing parentheses "(...)" ensure that re.split includes delimiters in the result list
            pattern = b"(\x1b\x50[\x00\x01]\x0a)"
            raw_chunks = re.split(pattern, citizen_bytes)

            citizen_chunks = []
            current_chunk = bytearray()

            for chunk in raw_chunks:
                if not chunk:
                    continue

                current_chunk.extend(chunk)

                # If this specific piece matches the delimiter pattern, the chunk is complete
                if re.match(pattern, chunk):
                    citizen_chunks.append(bytes(current_chunk))
                    current_chunk = bytearray()

            # If there are any remaining trailing bytes left without a closing delimiter
            if current_chunk:
                citizen_chunks.append(bytes(current_chunk))

            # If no delimiters were found at all, fallback to the entire raw block as a single chunk
            if not citizen_chunks:
                citizen_chunks = [citizen_bytes]

            # Process each individual citizen chunk sequentially
            for index, chunk in enumerate(citizen_chunks):
                logger.info(f"Processing citizen chunk {index + 1}/{len(citizen_chunks)} (size: {len(chunk)} bytes)")

                try:
                    # Convert the specific citizen chunk to ESC/POS
                    escpos_bytes = translate_citizen_ascii_to_escpos(chunk, enable_cutter=True, compress_newlines=args.compress_newlines)

                    # Convert ESC/POS to PNG format
                    png_bytes = escpos_to_png_stream(escpos_bytes, args.font)

                    # Send result to the socket
                    send_to_socket(png_bytes,args.yhk_socket)
                    logger.info(f"Successfully processed and sent chunk {index + 1} to socket.")
                except Exception as chunk_error:
                    logger.error(f"Failed to process chunk {index + 1}: {chunk_error}")


        except KeyboardInterrupt:
            logger.info("Exit requested by user.")
            break
        except Exception as e:
            logger.error(f"Error during processing: {e}")
            time.sleep(0.5)

def send_to_socket(data: bytes, socket_path: str):
    client_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client_socket.connect(socket_path)
        client_socket.sendall(data)
    except OSError as e:
        logger.error(f"Failed to connect or send data to Unix socket: {e}")
    finally:
        client_socket.close()

if __name__ == "__main__":
    main()

