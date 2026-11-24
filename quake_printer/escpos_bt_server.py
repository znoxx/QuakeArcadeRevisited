#!/usr/bin/env python3
import argparse
import os
import io
import socket
import logging
from time import sleep
import queue
import threading


class ESCPOSPrinterException(Exception):
    """General wrapper exception for all ESC/POS printer operations."""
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
logger = logging.getLogger("BT ESCPOS printer")
task_queue = queue.Queue()


def connect_to_printer(mac, channel):
    """Creates a new Bluetooth connection to the ESC/POS printer."""
    try:
        soc = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        soc.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
        soc.settimeout(10.0)  # Prevent the socket from hanging indefinitely
        soc.connect((mac, channel))
        logger.info(f"[+] Successfully connected to ESC/POS printer {mac}")
        return soc
    except Exception as e:
        raise ESCPOSPrinterException(f"Failed to connect to printer: {e}", original_exception=e)


def printer_worker(bt_mac, bt_channel):
    # FIXED: Establish the initial connection immediately when the thread starts
    logger.info("Initializing ESC/POS printer connection on worker startup...")
    try:
        printer_soc = connect_to_printer(bt_mac, bt_channel)
    except ESCPOSPrinterException as e:
        logger.error(f"Initial connection failed: {e}. Will retry connection on demand.")
        printer_soc = None

    while True:
        task = task_queue.get()
        try:
            # If the socket doesn't exist, try to connect before processing the task
            if printer_soc is None:
                try:
                    printer_soc = connect_to_printer(bt_mac, bt_channel)
                except ESCPOSPrinterException as e:
                    logger.error(f"Worker delay: {e}. Retrying task on next connection attempt...")
                    # Re-queue the task with a slight delay to avoid endless rapid looping
                    sleep(5)
                    task_queue.put(task)
                    continue

            raw_escpos_data = task["data"]
            logger.info(f"Sending {len(raw_escpos_data)} bytes of ESC/POS stream to printer...")

            # Forward the raw ESC/POS stream directly to the printer
            printer_soc.sendall(raw_escpos_data)
            logger.info("ESC/POS stream successfully sent to printer")

        except (OSError, socket.error) as net_err:
            logger.error(f"Network/Bluetooth error during printing: {net_err}. Resetting connection.")
            if printer_soc:
                try:
                    printer_soc.close()
                except:
                    pass
            printer_soc = None  # Socket is reset, a reconnect will happen on the next task iteration
            # Re-queue the task so it isn't lost due to the sudden disconnect
            task_queue.put(task)
            sleep(2)
        except Exception as e:
            logger.error(f"Critical error in printer worker (corrupted task skipped): {e}", exc_info=True)
        finally:
            task_queue.task_done()


def start_unix_socket_server(socket_path, bt_mac, bt_channel):
    # Remove the stale socket file if it exists
    try:
        if os.path.exists(socket_path):
            os.unlink(socket_path)
    except OSError as e:
        raise PrintServerException(f"Failed to remove stale socket file: {e}", original_exception=e)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    # Pass MAC address and channel parameters directly to the worker thread
    worker_thread = threading.Thread(
        target=printer_worker,
        args=(bt_mac, bt_channel),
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
        logger.info(f"[+] Server started. Waiting for ESC/POS data on {socket_path}...")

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
                received_bytes.close()  # Free BytesIO memory immediately

                if not payload:
                    continue

                logger.info(f"[Data Received]: Accumulated {len(payload)} bytes of raw stream")

                # Directly pass raw bytes payload to the execution queue
                task_queue.put({
                    "data": payload
                })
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
    # Configure command-line argument parser
    parser = argparse.ArgumentParser(description="Utility for forwarding raw ESC/POS streams via Unix socket.")
    parser.add_argument("-m", "--mac", type=str, required=True, help="Standard ESC/POS BT Printer MAC address")
    parser.add_argument("-s", "--socket", type=str, default="/tmp/escpos_printer.sock", help="Path to the Unix socket file")
    parser.add_argument("-c", "--channel", type=int, default=1, help="ESCPOS BT Printer Socket channel (usually 1 for generic RFCOMM)")

    args = parser.parse_args()
    start_unix_socket_server(args.socket, args.mac, args.channel)
