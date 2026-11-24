#!/usr/bin/env python3
import argparse
import os
import io
import socket
import logging
import queue
import threading

class PrintServerException(Exception):
    """General wrapper exception for all Unix socket print server operations."""
    def __init__(self, message: str, original_exception: Exception = None):
        super().__init__(message)
        self.original_exception = original_exception

# Configure logging (DEBUG, INFO, WARNING, ERROR, CRITICAL)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("Wired ESCPOS printer")
task_queue = queue.Queue()


def printer_worker(device_path):
    logger.info(f"Initializing wired printer worker for device: {device_path}")

    while True:
        task = task_queue.get()
        try:
            raw_escpos_data = task["data"]
            logger.info(f"Sending {len(raw_escpos_data)} bytes of ESC/POS stream to printer...")

            # Открываем устройство как обычный файл на запись байт и пишем поток напрямую
            with open(device_path, "wb") as printer_dev:
                printer_dev.write(raw_escpos_data)
                printer_dev.flush()

            logger.info("ESC/POS stream successfully sent to printer")

        except Exception as e:
            logger.error(f"Critical error in printer worker while writing to {device_path}: {e}", exc_info=True)
        finally:
            task_queue.task_done()


def start_unix_socket_server(socket_path, device_path):
    # Remove the stale socket file if it exists
    try:
        if os.path.exists(socket_path):
            os.unlink(socket_path)
    except OSError as e:
        raise PrintServerException(f"Failed to remove stale socket file: {e}", original_exception=e)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    # Pass device path parameter directly to the worker thread
    worker_thread = threading.Thread(
        target=printer_worker,
        args=(device_path,),
        daemon=True
    )

    try:
        try:
            server.bind(socket_path)
            server.listen(5)
        except OSError as e:
            raise PrintServerException(f"System error during Unix socket setup: {e}", original_exception=e)

        # Worker starts and waits for jobs in the queue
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
    parser = argparse.ArgumentParser(description="Utility for forwarding raw ESC/POS streams to printer device via Unix socket.")
    parser.add_argument("-d", "--device", type=str, default="/dev/usb/lp0", help="Path to the printer device node")
    parser.add_argument("-s", "--socket", type=str, default="/tmp/escpos_printer.sock", help="Path to the Unix socket file")

    args = parser.parse_args()
    start_unix_socket_server(args.socket, args.device)
