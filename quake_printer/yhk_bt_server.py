#!/usr/bin/env python3
import argparse
import os
import io
import socket
import struct

from PIL import Image, UnidentifiedImageError, ImageOps
import logging
from time import sleep
import queue
import threading


class YHKPrinterException(Exception):
    """General wrapper exception for all YHK printer operations."""
    def __init__(self, message: str, original_exception: Exception = None):
        super().__init__(message)
        self.original_exception = original_exception

class PrintServerException(Exception):
    """General wrapper exception for all Unix socket print server operations."""
    def __init__(self, message: str, original_exception: Exception = None):
        super().__init__(message)
        self.original_exception = original_exception

# Configure logging (DEBUG, INFO, WARNING, ERROR, CRITICAL)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",  # Format: Time [Level] Message
    datefmt="%Y-%m-%d %H:%M:%S",  # Time format
)
logger = logging.getLogger("BT printer")
task_queue = queue.Queue()

def initialize_printer(soc):
    soc.send(b"\x1b\x40")

def get_printer_status(soc):
    soc.send(b"\x1e\x47\x03")
    try:
        return soc.recv(38)
    except socket.timeout:
        return b"Timeout getting status"

def send_start_print_sequence(soc):
    soc.send(b"\x1d\x49\xf0\x19")

def send_end_print_sequence(soc):
    soc.send(b"\x0a\x0a\x0a\x0a")

def calculate_print_duration(img: Image.Image) -> float:
    """
    Calculates the time (in seconds) required for physical
    printing of the image on the YHK thermal printer.
    """
    height_px = img.height
    time_per_row = 0.026
    base_overhead = 4.0
    estimated_time = (height_px * time_per_row) + base_overhead
    return max(estimated_time, 2.0)

def print_image(soc, im, rotate=False):
    printer_width = 384
    if im.width > printer_width:
        height = int(im.height * (printer_width / im.width))
        im = im.resize((printer_width, height))

    if im.width < printer_width:
        padded_image = Image.new("1", (printer_width, im.height), 1)
        padded_image.paste(im)
        im = padded_image

    if rotate:
        im = im.rotate(180)

    im = ImageOps.invert(im.convert('L')).convert('1')

    approximate_print_time = calculate_print_duration(im)
    logger.info(f"Approximate print time: {approximate_print_time:.2f}s")

    buf = b''.join((bytearray(b'\x1d\x76\x30\x00'),
                    struct.pack('2B', int(im.size[0] / 8 % 256), int(im.size[0] / 8 / 256)),
                    struct.pack('2B', int(im.size[1] % 256), int(im.size[1] / 256)),
                    im.tobytes()))

    initialize_printer(soc)
    sleep(.5)
    send_start_print_sequence(soc)
    sleep(.5)
    soc.send(buf)
    sleep(.5)
    send_end_print_sequence(soc)
    sleep(.5)
    sleep(approximate_print_time)

    try:
        logger.info(f"Printer response: {get_printer_status(soc)}")
    except Exception as e:
        logger.warning(f"Could not get printer status after printing: {e}")

def connect_to_printer(mac, channel):
    """Creates a new Bluetooth connection to the printer."""
    try:
        soc = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        soc.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
        soc.settimeout(10.0)
        soc.connect((mac, channel))
        logger.info(f"[+] Successfully connected to printer {mac}")
        return soc
    except Exception as e:
        raise YHKPrinterException(f"Failed to connect to printer: {e}", original_exception=e)

def printer_worker(yhk_mac, yhk_channel):
    # FIXED: Establish the initial connection immediately when the thread starts
    logger.info("Initializing printer connection on worker startup...")
    try:
        printer_soc = connect_to_printer(yhk_mac, yhk_channel)
    except YHKPrinterException as e:
        logger.error(f"Initial connection failed: {e}. Will retry connection on demand.")
        printer_soc = None

    while True:
        task = task_queue.get()
        try:
            # If the socket doesn't exist or dropped, try to reconnect before processing the task
            if printer_soc is None:
                try:
                    printer_soc = connect_to_printer(yhk_mac, yhk_channel)
                except YHKPrinterException as e:
                    logger.error(f"Worker delay: {e}. Retrying task on next connection attempt...")
                    sleep(5)
                    task_queue.put(task)
                    continue

            raw_data = task["data"]
            rotate = task["rotate"]

            with Image.open(io.BytesIO(raw_data)) as img:
                img.load()
                logger.info(f"Starting print task: {img.size[0]}x{img.size[1]}px")
                print_image(printer_soc, img, rotate)
                logger.info("Image successfully processed and sent to printer")

        except (OSError, socket.error) as net_err:
            logger.error(f"Network/Bluetooth error during printing: {net_err}. Resetting connection.")
            if printer_soc:
                try:
                    printer_soc.close()
                except:
                    pass
            printer_soc = None
            task_queue.put(task)
            sleep(2)
        except Exception as e:
            logger.error(f"Critical error in printer worker (corrupted task skipped): {e}", exc_info=True)
        finally:
            task_queue.task_done()

def start_unix_socket_server(socket_path, yhk_mac, yhk_channel, rotate=False):
    try:
        if os.path.exists(socket_path):
            os.unlink(socket_path)
    except OSError as e:
        raise PrintServerException(f"Failed to remove stale socket file: {e}", original_exception=e)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    worker_thread = threading.Thread(
        target=printer_worker,
        args=(yhk_mac, yhk_channel),
        daemon=True
    )

    try:
        try:
            server.bind(socket_path)
            server.listen(5)
        except OSError as e:
            raise PrintServerException(f"System error during Unix socket setup: {e}", original_exception=e)

        # Worker starts and triggers the immediate connection attempt
        worker_thread.start()
        logger.info(f"[+] Server started. Waiting for data on {socket_path}...")

        while True:
            connection, client_address = server.accept()
            try:
                received_bytes = io.BytesIO()
                while True:
                    data = connection.recv(4096)
                    if not data:
                        break
                    received_bytes.write(data)

                payload = received_bytes.getvalue()
                received_bytes.close()

                if not payload:
                    continue

                try:
                    with Image.open(io.BytesIO(payload)) as img:
                        img.load()
                        logger.info(f"[Image Validated]: {img.size[0]}x{img.size[1]}px, {img.mode}")

                    task_queue.put({
                        "data": payload,
                        "rotate": rotate
                    })
                except UnidentifiedImageError:
                    logger.error(f"Received data ({len(payload)} bytes) is not a valid image format")
            except Exception as e:
                logger.error(f"Error accepting connection: {e}")
            finally:
                connection.close()

    except KeyboardInterrupt:
        logger.info("\n[-] Server stopped by user.")
    finally:
        server.close()
        if os.path.exists(socket_path):
            os.remove(socket_path)
            logger.info("[+] Socket file successfully removed.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Utility for listening to a Unix socket.")
    parser.add_argument("-m", "--mac", type=str, required=True, help="YHK BT Printer MAC address")
    parser.add_argument("-s", "--socket", type=str, default="/tmp/yhk_printer.sock", help="Path to the Unix socket file")
    parser.add_argument("-c", "--channel", type=int, default=2, help="YHK BT Printer Socket channel")
    parser.add_argument("--rotate", action="store_true", help="Rotate image by 180 degrees")

    args = parser.parse_args()
    start_unix_socket_server(args.socket, args.mac, args.channel, args.rotate)
