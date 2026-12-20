import socket
import struct
import threading
import time

import pytest

from scpi_emulator.hislip_transport import (
    ASYNC_DEVICE_CLEAR,
    ASYNC_DEVICE_CLEAR_ACKNOWLEDGE,
    ASYNC_INITIALIZE,
    ASYNC_INITIALIZE_RESPONSE,
    ASYNC_LOCK,
    ASYNC_LOCK_INFO,
    ASYNC_LOCK_INFO_RESPONSE,
    ASYNC_LOCK_RESPONSE,
    ASYNC_MAX_MSG_SIZE,
    ASYNC_MAX_MSG_SIZE_RESPONSE,
    ASYNC_SERVICE_REQUEST,
    ASYNC_STATUS_QUERY,
    ASYNC_STATUS_RESPONSE,
    DATA_END,
    DEVICE_CLEAR_ACKNOWLEDGE,
    DEVICE_CLEAR_COMPLETE,
    ERROR,
    ERROR_MESSAGE_TOO_LARGE,
    FATAL_ERROR,
    FATAL_MAX_CLIENTS,
    HEADER,
    INITIALIZE,
    INITIALIZE_RESPONSE,
    KEEPALIVE_IDLE_SECONDS,
    PROTOCOL_VERSION,
    SESSION_POLL_TIMEOUT,
    SESSION_SEND_TIMEOUT,
    TRIGGER,
    HiSLIPMessage,
    HiSLIPServer,
    _Session,
    receive_message,
    send_message,
)
from scpi_emulator.instrument import SCPIInstrument
from scpi_emulator.scpi import TriggerSource


@pytest.fixture
def running_hislip():
    instrument = SCPIInstrument("HiSLIP Test", "hislip_test")
    instrument.add_command("VOLT (.+)", "OK", "range:0,10")
    instrument.add_command("VOLT?", "5")
    instrument.link_stateful_commands()
    server = HiSLIPServer(instrument, port=0)
    assert server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.mark.parametrize("partial", [b"H", HiSLIPMessage(DATA_END, payload=b"*IDN?").encode()[:-1]])
def test_incomplete_frame_releases_session(partial):
    server = HiSLIPServer(SCPIInstrument("Deadline", "deadline"), port=0, frame_timeout=0.15)
    assert server.start()
    try:
        sync, asynchronous = open_channels(server)
        with sync, asynchronous:
            time.sleep(0.25)
            send_message(sync, HiSLIPMessage(DATA_END, payload=b"*IDN?"))
            assert receive_message(sync).payload
            sync.sendall(partial)
            assert sync.recv(1) == b""
        sync, asynchronous = open_channels(server)
        with sync, asynchronous:
            send_message(sync, HiSLIPMessage(DATA_END, payload=b"*IDN?"))
            assert receive_message(sync).payload
    finally:
        server.stop()


def open_channels(server):
    sync = socket.create_connection((server.host, server.port), timeout=2)
    sync.settimeout(2)
    parameter = (1 << 24) | int.from_bytes(b"IV", "big")
    send_message(sync, HiSLIPMessage(INITIALIZE, parameter=parameter, payload=b"hislip0"))
    initialized = receive_message(sync)
    assert initialized.message_type == INITIALIZE_RESPONSE
    assert initialized.parameter >> 16 == PROTOCOL_VERSION
    session_id = initialized.parameter & 0xFFFF

    asynchronous = socket.create_connection((server.host, server.port), timeout=2)
    asynchronous.settimeout(2)
    send_message(asynchronous, HiSLIPMessage(ASYNC_INITIALIZE, parameter=session_id))
    response = receive_message(asynchronous)
    assert response.message_type == ASYNC_INITIALIZE_RESPONSE
    assert response.parameter.to_bytes(4, "big") == b"SCPI"
    return sync, asynchronous


def exchange(sync, command, message_id=0xFFFFFF00):
    send_message(sync, HiSLIPMessage(DATA_END, parameter=message_id, payload=command))
    response = receive_message(sync)
    assert response.message_type == DATA_END
    assert response.parameter == message_id
    return response.payload


def test_initialization_query_maximum_size_lock_status_and_single_session(running_hislip):
    sync, asynchronous = open_channels(running_hislip)
    extra = socket.create_connection((running_hislip.host, running_hislip.port), timeout=2)
    try:
        parameter = (1 << 24) | int.from_bytes(b"IV", "big")
        send_message(extra, HiSLIPMessage(INITIALIZE, parameter=parameter, payload=b"hislip0"))
        refused = receive_message(extra)
        assert (refused.message_type, refused.control_code) == (FATAL_ERROR, FATAL_MAX_CLIENTS)

        send_message(
            asynchronous,
            HiSLIPMessage(ASYNC_MAX_MSG_SIZE, payload=struct.pack("!Q", 2 * 1024 * 1024)),
        )
        maximum = receive_message(asynchronous)
        assert maximum.message_type == ASYNC_MAX_MSG_SIZE_RESPONSE
        assert struct.unpack("!Q", maximum.payload)[0] == 1024 * 1024

        assert exchange(sync, b"*IDN?\n").startswith(b"SCPI_Emulator,HiSLIP Test,hislip_test,")

        send_message(asynchronous, HiSLIPMessage(ASYNC_LOCK, control_code=1))
        assert receive_message(asynchronous).control_code == 1
        send_message(asynchronous, HiSLIPMessage(ASYNC_LOCK_INFO))
        lock_info = receive_message(asynchronous)
        assert (lock_info.message_type, lock_info.control_code, lock_info.parameter) == (
            ASYNC_LOCK_INFO_RESPONSE,
            1,
            1,
        )
        send_message(asynchronous, HiSLIPMessage(ASYNC_LOCK, control_code=0))
        assert receive_message(asynchronous).message_type == ASYNC_LOCK_RESPONSE

        running_hislip.instrument.status.set_service_request_enable(4)
        running_hislip.instrument.error_queue.push(-113, "serial poll")
        send_message(asynchronous, HiSLIPMessage(ASYNC_STATUS_QUERY, parameter=0xFFFFFF00))
        status = receive_message(asynchronous)
        assert (status.message_type, status.control_code) == (ASYNC_STATUS_RESPONSE, 68)
    finally:
        extra.close()
        asynchronous.close()
        sync.close()


def test_clear_trigger_srq_and_oversized_message(running_hislip):
    sync, asynchronous = open_channels(running_hislip)
    try:
        running_hislip.instrument.state["VOLT"] = "7.5"
        running_hislip.instrument.error_queue.push(-113, "clear me")
        send_message(asynchronous, HiSLIPMessage(ASYNC_DEVICE_CLEAR))
        assert receive_message(asynchronous).message_type == ASYNC_DEVICE_CLEAR_ACKNOWLEDGE
        send_message(sync, HiSLIPMessage(DEVICE_CLEAR_COMPLETE))
        assert receive_message(sync).message_type == DEVICE_CLEAR_ACKNOWLEDGE
        assert running_hislip.instrument.state["VOLT"] == "7.5"
        assert len(running_hislip.instrument.error_queue) == 0

        running_hislip.instrument.acquisition.set_trigger_source(TriggerSource.BUS)
        running_hislip.instrument.acquisition.initiate()
        send_message(sync, HiSLIPMessage(TRIGGER, parameter=0xFFFFFF02))

        send_message(sync, HiSLIPMessage(DATA_END, parameter=0xFFFFFF02, payload=b"*ESE 1"))
        send_message(sync, HiSLIPMessage(DATA_END, parameter=0xFFFFFF04, payload=b"*SRE 32"))
        operation = running_hislip.instrument.begin_operation("sweep")
        send_message(sync, HiSLIPMessage(DATA_END, parameter=0xFFFFFF06, payload=b"*OPC"))
        operation.complete()
        service_request = receive_message(asynchronous)
        assert service_request.message_type == ASYNC_SERVICE_REQUEST
        assert service_request.control_code == 96
    finally:
        asynchronous.close()
        sync.close()

    oversized = socket.create_connection((running_hislip.host, running_hislip.port), timeout=2)
    oversized.settimeout(2)
    try:
        oversized.sendall(HEADER.pack(b"HS", INITIALIZE, 0, 0, 1024 * 1024 + 1))
        response = receive_message(oversized)
        assert (response.message_type, response.control_code) == (ERROR, ERROR_MESSAGE_TOO_LARGE)
    finally:
        oversized.close()


def test_dashboard_control_serializes_with_the_hislip_session(running_hislip) -> None:
    assert running_hislip.execute_control_command("SYST:VERS?") == "1999.0"
    sync, asynchronous = open_channels(running_hislip)
    try:
        with pytest.raises(RuntimeError, match="active client session"):
            running_hislip.execute_control_command("*IDN?")
    finally:
        asynchronous.close()
        sync.close()

    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        try:
            if running_hislip.execute_control_command("SYST:VERS?") == "1999.0":
                return
        except RuntimeError:
            time.sleep(0.01)
    raise AssertionError("HiSLIP session lock was not released")


def test_real_pyvisa_hislip_query_clear_trigger_and_serial_poll(running_hislip) -> None:
    pyvisa = pytest.importorskip("pyvisa")
    manager = pyvisa.ResourceManager("@py")
    resource = None
    try:
        resource = manager.open_resource(f"TCPIP0::127.0.0.1::hislip0,{running_hislip.port}::INSTR")
        resource.timeout = 2000
        assert resource.query("*IDN?").startswith("SCPI_Emulator,HiSLIP Test,hislip_test,")
        resource.write("VOLT 7.5")
        assert resource.read().strip() == "OK"
        resource.clear()
        assert resource.query("VOLT?").strip() == "7.5"

        running_hislip.instrument.status.set_service_request_enable(4)
        running_hislip.instrument.error_queue.push(-113, "serial poll")
        assert resource.read_stb() == 68

        running_hislip.instrument.acquisition.set_trigger_source(TriggerSource.BUS)
        running_hislip.instrument.acquisition.initiate()
        # PyVISA-Py 0.8 does not yet expose assert_trigger on its HiSLIP
        # session, so exercise the same client protocol implementation directly.
        resource.visalib.sessions[resource.session].interface.trigger()
    finally:
        if resource is not None:
            resource.close()
        manager.close()


def test_native_pyvisa_hislip_query_status_and_opc_service_request() -> None:
    pyvisa = pytest.importorskip("pyvisa")
    try:
        manager = pyvisa.ResourceManager()
    except OSError:
        pytest.skip("a native VISA library is not installed")
    if type(manager.visalib).__module__.startswith("pyvisa_py"):
        manager.close()
        pytest.skip("native VISA is not available")

    instrument = SCPIInstrument("Native HiSLIP", "native_hislip")
    server = HiSLIPServer(instrument, port=0)
    assert server.start()
    resource = None
    try:
        resource = manager.open_resource(f"TCPIP0::127.0.0.1::hislip0,{server.port}::INSTR")
        resource.timeout = 2000
        assert resource.query("*IDN?").startswith("SCPI_Emulator,Native HiSLIP,native_hislip,")
        assert resource.read_stb() == 0

        resource.enable_event(
            pyvisa.constants.EventType.service_request,
            pyvisa.constants.EventMechanism.queue,
        )
        resource.write("*ESE 1")
        resource.write("*SRE 32")
        operation = instrument.begin_operation("native HiSLIP sweep")
        resource.write("*OPC")
        operation.complete()

        event = resource.wait_on_event(pyvisa.constants.EventType.service_request, 2000)
        assert event.timed_out is False
        assert resource.read_stb() == 96
    finally:
        if resource is not None:
            resource.close()
        manager.close()
        server.stop()


def test_hislip_sockets_enable_keepalive_and_idle_polling(running_hislip) -> None:
    sync, asynchronous = open_channels(running_hislip)
    try:
        session = running_hislip._session
        connections = (session.sync, session.async_socket)
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            if all(connection.gettimeout() == SESSION_POLL_TIMEOUT for connection in connections):
                break
            time.sleep(0.01)
        for connection in connections:
            assert connection.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) == 1
            assert connection.gettimeout() == SESSION_POLL_TIMEOUT
            idle = getattr(socket, "TCP_KEEPIDLE", None)
            if idle is not None:
                assert connection.getsockopt(socket.IPPROTO_TCP, idle) == KEEPALIVE_IDLE_SECONDS
    finally:
        asynchronous.close()
        sync.close()


class _BlockingSocket:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self._timeout: float | None = None

    def gettimeout(self) -> float | None:
        return self._timeout

    def settimeout(self, value: float | None) -> None:
        self._timeout = value

    def send(self, data: bytes | memoryview) -> int:
        self.started.set()
        assert self.release.wait(2)
        return len(data)


def test_srq_send_does_not_hold_the_server_lock() -> None:
    instrument = SCPIInstrument("SRQ", "srq")
    instrument.status.set_service_request_enable(4)
    instrument.error_queue.push(-113, "held")
    server = HiSLIPServer(instrument, port=0)
    blocker = _BlockingSocket()
    session = _Session(1, socket.socket(), async_socket=blocker)
    session.ready.set()
    server._session = session
    server._srq_pending_since = time.monotonic() - 1
    server.running = True
    thread = threading.Thread(target=server._monitor_srq, daemon=True)
    thread.start()
    try:
        assert blocker.started.wait(1)
        assert server._lock.acquire(timeout=0.2)
        server._lock.release()
    finally:
        server.running = False
        blocker.release.set()
        thread.join(1)
        session.sync.close()
    assert not thread.is_alive()


def test_async_device_clear_waits_for_the_sync_command(running_hislip) -> None:
    sync, asynchronous = open_channels(running_hislip)
    entered = threading.Event()
    release = threading.Event()
    original = running_hislip.instrument.queue_command_response

    def blocked(command, **kwargs):
        entered.set()
        assert release.wait(2)
        return original(command, **kwargs)

    running_hislip.instrument.queue_command_response = blocked
    worker = threading.Thread(target=lambda: exchange(sync, b"*IDN?\n"))
    worker.start()
    try:
        assert entered.wait(2)
        send_message(asynchronous, HiSLIPMessage(ASYNC_DEVICE_CLEAR))
        asynchronous.settimeout(0.15)
        with pytest.raises(socket.timeout):
            receive_message(asynchronous)
        release.set()
        asynchronous.settimeout(2)
        assert receive_message(asynchronous).message_type == ASYNC_DEVICE_CLEAR_ACKNOWLEDGE
        worker.join(2)
        assert not worker.is_alive()
    finally:
        release.set()
        worker.join(1)
        asynchronous.close()
        sync.close()


def test_delayed_payload_is_not_parsed_as_a_new_header() -> None:
    instrument = SCPIInstrument("Delayed HiSLIP", "delayed")
    server = HiSLIPServer(instrument, port=0, session_poll_timeout=0.05)
    assert server.start()
    sync, asynchronous = open_channels(server)
    try:
        encoded = HiSLIPMessage(DATA_END, parameter=7, payload=b"*IDN?\n").encode()
        sync.sendall(encoded[: HEADER.size])
        time.sleep(0.2)
        sync.sendall(encoded[HEADER.size :])
        response = receive_message(sync)
        assert response.message_type == DATA_END
        assert response.parameter == 7
        assert response.payload.startswith(b"SCPI_Emulator,Delayed HiSLIP,delayed,")
        assert server._session is not None and not server._session.closed
    finally:
        asynchronous.close()
        sync.close()
        server.stop()


class _TimeoutThenSend:
    def __init__(self) -> None:
        self.timeout: float | None = 0.05
        self.observed: list[float | None] = []
        self.buffer = bytearray()
        self.attempts = 0

    def gettimeout(self) -> float | None:
        return self.timeout

    def settimeout(self, value: float | None) -> None:
        self.timeout = value

    def send(self, data: bytes | memoryview) -> int:
        self.observed.append(self.timeout)
        self.attempts += 1
        if self.attempts == 1:
            raise socket.timeout()
        chunk = bytes(data[:8])
        self.buffer.extend(chunk)
        return len(chunk)


def test_send_retries_timeouts_without_using_the_receive_poll_timeout() -> None:
    connection = _TimeoutThenSend()
    message = HiSLIPMessage(DATA_END, payload=b"abcdef")

    send_message(connection, message)

    assert connection.timeout == 0.05
    assert connection.observed
    assert set(connection.observed) == {SESSION_SEND_TIMEOUT}
    assert bytes(connection.buffer) == message.encode()


def test_send_unblocks_when_the_socket_is_closed() -> None:
    class ClosedDuringSend:
        def __init__(self) -> None:
            self.timeout: float | None = 0.05
            self.started = threading.Event()
            self.release = threading.Event()

        def gettimeout(self) -> float | None:
            return self.timeout

        def settimeout(self, value: float | None) -> None:
            self.timeout = value

        def send(self, _data: bytes | memoryview) -> int:
            self.started.set()
            assert self.release.wait(2)
            raise ConnectionAbortedError("socket closed")

    connection = ClosedDuringSend()
    outcome: list[BaseException] = []

    def send() -> None:
        try:
            send_message(connection, HiSLIPMessage(DATA_END, payload=b"abc"))
        except OSError as error:
            outcome.append(error)

    thread = threading.Thread(target=send)
    thread.start()
    assert connection.started.wait(1)
    assert connection.timeout == SESSION_SEND_TIMEOUT
    connection.release.set()
    thread.join(1)
    assert not thread.is_alive()
    assert isinstance(outcome[0], ConnectionAbortedError)
    assert connection.timeout == 0.05
