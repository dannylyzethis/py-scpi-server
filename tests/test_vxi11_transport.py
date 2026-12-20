import socket
import struct
import threading
import time

import pytest

from scpi_emulator.instrument import SCPIInstrument
from scpi_emulator.scpi import TriggerSource
from scpi_emulator.vxi11_transport import (
    DEVICE_ASYNC_PROGRAM,
    DEVICE_CORE_PROGRAM,
    DEVICE_INTR_PROGRAM,
    DEVICE_VERSION,
    FLAG_END,
    FLAG_WAITLOCK,
    PORTMAP_PROGRAM,
    PORTMAP_VERSION,
    READ_REASON_END,
    RPC_ACCEPTED,
    RPC_CALL,
    RPC_REPLY,
    RPC_SUCCESS,
    RPC_VERSION,
    VXI_DEVICE_LOCKED,
    VXI_INVALID_LINK,
    VXI_IO_TIMEOUT,
    VXI_NO_LOCK_HELD,
    VXI_PARAMETER_ERROR,
    VXI_SUCCESS,
    RpcTcpServer,
    VXI11Server,
    XdrError,
    XdrReader,
    XdrWriter,
    receive_record,
    send_record,
)


def _rpc_request(program, version, procedure, arguments=b"", xid=1234) -> bytes:
    return (
        XdrWriter()
        .u32(xid)
        .u32(RPC_CALL)
        .u32(RPC_VERSION)
        .u32(program)
        .u32(version)
        .u32(procedure)
        .u32(0)
        .opaque(b"")
        .u32(0)
        .opaque(b"")
        .build()
        + arguments
    )


def _read_rpc(client, xid):
    response = receive_record(client)
    reader = XdrReader(response)
    assert reader.u32() == xid
    assert reader.u32() == RPC_REPLY
    assert reader.u32() == RPC_ACCEPTED
    reader.skip_auth()
    assert reader.u32() == RPC_SUCCESS
    return reader


def rpc_on(client, program, version, procedure, arguments=b"", xid=1234):
    send_record(client, _rpc_request(program, version, procedure, arguments, xid))
    return _read_rpc(client, xid)


def rpc_call(host, port, program, version, procedure, arguments=b"", xid=1234):
    with socket.create_connection((host, port), timeout=2) as client:
        client.settimeout(2)
        return rpc_on(client, program, version, procedure, arguments, xid)


class CoreChannel:
    """One persistent VXI-11 core connection, which owns the links it creates."""

    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.client = socket.create_connection((host, port), timeout=2)
        self.client.settimeout(2)

    def call(self, procedure, arguments=b"", xid=1234):
        return rpc_on(
            self.client,
            DEVICE_CORE_PROGRAM,
            DEVICE_VERSION,
            procedure,
            arguments,
            xid,
        )

    def close(self) -> None:
        try:
            self.client.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def create_link(channel: CoreChannel, *, lock=False):
    arguments = XdrWriter().i32(99).boolean(lock).u32(1000).opaque(b"inst0").build()
    response = channel.call(10, arguments)
    return response.i32(), response.i32(), response.u32(), response.u32()


def wait_until(predicate, timeout=1.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate()


def generic(link):
    return XdrWriter().i32(link).i32(0).u32(1000).u32(1000).build()


@pytest.fixture
def running_vxi11():
    instrument = SCPIInstrument("VXI Test", "vxi_test")
    instrument.add_command("VOLT (.+)", "OK", "range:0,10")
    instrument.add_command("VOLT?", "5")
    instrument.link_stateful_commands()
    server = VXI11Server(instrument, portmapper_port=0)
    assert server.start()
    try:
        yield server
    finally:
        server.stop()


def test_portmapper_create_link_query_and_destroy(running_vxi11) -> None:
    server = running_vxi11
    mapping = XdrWriter().u32(DEVICE_CORE_PROGRAM).u32(1).u32(6).u32(0).build()
    response = rpc_call(
        server.host,
        server.portmapper.port,
        PORTMAP_PROGRAM,
        PORTMAP_VERSION,
        3,
        mapping,
    )
    assert response.u32() == server.port

    with CoreChannel(server.host, server.port) as channel:
        error, link, abort_port, max_receive = create_link(channel)
        assert (error, abort_port, max_receive) == (
            VXI_SUCCESS,
            server.async_server.port,
            1024 * 1024,
        )

        write = XdrWriter().i32(link).u32(1000).u32(1000).i32(FLAG_END).opaque(b"*IDN?\n").build()
        response = channel.call(11, write)
        assert (response.i32(), response.u32()) == (VXI_SUCCESS, 6)
        response = channel.call(13, generic(link))
        assert (response.i32(), response.u32()) == (VXI_SUCCESS, 16)

        read = XdrWriter().i32(link).u32(4096).u32(1000).u32(1000).i32(0).u32(0).build()
        response = channel.call(12, read)
        assert response.i32() == VXI_SUCCESS
        assert response.i32() & READ_REASON_END
        assert response.opaque().decode().startswith("SCPI_Emulator,VXI Test,vxi_test,")
        response = channel.call(13, generic(link))
        assert (response.i32(), response.u32()) == (VXI_SUCCESS, 0)

        response = channel.call(23, XdrWriter().i32(link).build())
        assert response.i32() == VXI_SUCCESS


def test_single_link_lock_serial_poll_trigger_and_device_clear(running_vxi11) -> None:
    server = running_vxi11
    with (
        CoreChannel(server.host, server.port) as channel,
        CoreChannel(server.host, server.port) as other,
    ):
        error, link, _, _ = create_link(channel, lock=True)
        assert error == VXI_SUCCESS
        assert create_link(other)[0] == VXI_DEVICE_LOCKED

        server.instrument.status.set_service_request_enable(4)
        server.instrument.error_queue.push(-113, "test")
        response = channel.call(13, generic(link))
        assert response.i32() == VXI_SUCCESS
        assert response.u32() == 68

        server.instrument.acquisition.set_trigger_source(TriggerSource.BUS)
        server.instrument.acquisition.initiate()
        response = channel.call(14, generic(link))
        assert response.i32() == VXI_SUCCESS

        server.instrument.state["VOLT"] = "7.5"
        response = channel.call(15, generic(link))
        assert response.i32() == VXI_SUCCESS
        assert server.instrument.state["VOLT"] == "7.5"
        assert len(server.instrument.error_queue) == 0


def test_abort_channel_cancels_pending_instrument_work(running_vxi11) -> None:
    server = running_vxi11
    with CoreChannel(server.host, server.port) as channel:
        error, link, abort_port, _ = create_link(channel)
        assert error == VXI_SUCCESS
        operation = server.instrument.begin_operation("long sweep")

        response = rpc_call(
            server.host,
            abort_port,
            DEVICE_ASYNC_PROGRAM,
            DEVICE_VERSION,
            1,
            XdrWriter().i32(link).build(),
        )

        assert response.i32() == VXI_SUCCESS
        assert operation.done is True


def test_opc_service_request_uses_interrupt_channel(running_vxi11) -> None:
    server = running_vxi11
    received = []
    event = threading.Event()

    def interrupt(procedure, reader):
        assert procedure == 30
        received.append(reader.opaque())
        event.set()
        return b""

    callback = RpcTcpServer(DEVICE_INTR_PROGRAM, 1, interrupt, host="127.0.0.1", port=0)
    callback.start()
    try:
        with CoreChannel(server.host, server.port) as channel:
            error, link, _, _ = create_link(channel)
            assert error == VXI_SUCCESS
            host = struct.unpack("!I", socket.inet_aton("127.0.0.1"))[0]
            interrupt_channel = (
                XdrWriter()
                .u32(host)
                .u32(callback.port)
                .u32(DEVICE_INTR_PROGRAM)
                .u32(1)
                .i32(0)
                .build()
            )
            assert channel.call(25, interrupt_channel).i32() == VXI_SUCCESS
            enable = XdrWriter().i32(link).boolean(True).opaque(b"opc-handle").build()
            assert channel.call(20, enable).i32() == VXI_SUCCESS

            server.instrument.process_command("*ESE 1")
            server.instrument.process_command("*SRE 32")
            operation = server.instrument.begin_operation("sweep")
            server.instrument.process_command("*OPC")
            operation.complete()

            assert event.wait(2)
            assert received == [b"opc-handle"]
            response = channel.call(13, generic(link))
            assert response.i32() == VXI_SUCCESS
            assert response.u32() == 96
    finally:
        callback.stop()


@pytest.mark.parametrize("partial", [b"\x80", struct.pack("!I", 0x80000004) + b"x", bytes(4)])
def test_stalled_rpc_record_releases_link(partial):
    server = VXI11Server(
        SCPIInstrument("Deadline", "deadline"), portmapper_port=0, frame_timeout=0.15
    )
    assert server.start()
    try:
        with CoreChannel(server.host, server.port) as channel:
            assert create_link(channel)[0] == VXI_SUCCESS
            channel.client.sendall(partial)
            assert channel.client.recv(1) == b""
            wait_until(lambda: not server._links)
        with CoreChannel(server.host, server.port) as fresh:
            assert create_link(fresh)[0] == VXI_SUCCESS
    finally:
        server.stop()


def test_rpc_fragments_share_one_absolute_deadline(monkeypatch):
    from types import SimpleNamespace

    from scpi_emulator import frame_reader

    # The first marker starts the clock. Both payloads arrive promptly on
    # their own, but the complete record takes longer than one second.
    ticks = iter([0.0, 0.4, 0.8, 1.2])
    monkeypatch.setattr(frame_reader, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    client, server = socket.socketpair()
    with client, server:
        client.sendall(struct.pack("!I", 1) + b"a" + struct.pack("!I", 0x80000001) + b"b")
        with pytest.raises(ConnectionError, match="assembly timed out"):
            receive_record(server, frame_timeout=1)


def test_idle_core_connection_keeps_its_link_until_disconnect() -> None:
    instrument = SCPIInstrument("Idle VXI", "idle_vxi")
    server = VXI11Server(instrument, portmapper_port=0, client_poll_timeout=0.05)
    assert server.start()
    try:
        channel = CoreChannel(server.host, server.port)
        error, link, _, _ = create_link(channel)
        assert error == VXI_SUCCESS
        time.sleep(0.2)
        write = XdrWriter().i32(link).u32(1000).u32(1000).i32(FLAG_END).opaque(b"*IDN?\n").build()
        assert channel.call(11, write).i32() == VXI_SUCCESS
        channel.close()

        def forgotten() -> bool:
            try:
                with CoreChannel(server.host, server.port) as probe:
                    return probe.call(11, write).i32() == VXI_INVALID_LINK
            except OSError:
                return False

        wait_until(forgotten)
        with CoreChannel(server.host, server.port) as fresh:
            assert create_link(fresh)[0] == VXI_SUCCESS
    finally:
        server.stop()


def test_device_lock_blocks_other_links_until_it_is_released(running_vxi11) -> None:
    server = running_vxi11
    with (
        CoreChannel(server.host, server.port) as owner,
        CoreChannel(server.host, server.port) as other,
    ):
        owner_error, owner_link, _, _ = create_link(owner)
        assert owner_error == VXI_SUCCESS
        other_error, other_link, _, _ = create_link(other)
        assert other_error == VXI_SUCCESS
        lock = XdrWriter().i32(owner_link).i32(0).u32(0).build()
        assert owner.call(18, lock).i32() == VXI_SUCCESS
        assert owner.call(18, lock).i32() == VXI_SUCCESS

        waiting = (
            XdrWriter()
            .i32(other_link)
            .u32(1000)
            .u32(40)
            .i32(FLAG_WAITLOCK | FLAG_END)
            .opaque(b"*IDN?\n")
            .build()
        )
        assert other.call(11, waiting).i32() == VXI_IO_TIMEOUT
        blocked = (
            XdrWriter().i32(other_link).u32(1000).u32(0).i32(FLAG_END).opaque(b"*IDN?\n").build()
        )
        assert other.call(11, blocked).i32() == VXI_DEVICE_LOCKED
        other_lock = XdrWriter().i32(other_link).i32(0).u32(0).build()
        assert other.call(18, other_lock).i32() == VXI_DEVICE_LOCKED

        owned = (
            XdrWriter().i32(owner_link).u32(1000).u32(0).i32(FLAG_END).opaque(b"*IDN?\n").build()
        )
        assert owner.call(11, owned).i32() == VXI_SUCCESS
        assert owner.call(19, XdrWriter().i32(owner_link).build()).i32() == VXI_SUCCESS
        assert other.call(11, blocked).i32() == VXI_SUCCESS
        assert owner.call(19, XdrWriter().i32(owner_link).build()).i32() == VXI_NO_LOCK_HELD


def test_srq_callback_cannot_target_an_arbitrary_host_or_server_port(
    running_vxi11, monkeypatch
) -> None:
    server = running_vxi11
    with CoreChannel(server.host, server.port) as channel:
        assert create_link(channel)[0] == VXI_SUCCESS
        external = struct.unpack("!I", socket.inet_aton("8.8.8.8"))[0]
        external_channel = (
            XdrWriter().u32(external).u32(80).u32(DEVICE_INTR_PROGRAM).u32(1).i32(0).build()
        )
        assert channel.call(25, external_channel).i32() == VXI_PARAMETER_ERROR
        loopback = struct.unpack("!I", socket.inet_aton("127.0.0.1"))[0]
        server_port = (
            XdrWriter()
            .u32(loopback)
            .u32(server.port)
            .u32(DEVICE_INTR_PROGRAM)
            .u32(1)
            .i32(0)
            .build()
        )
        assert channel.call(25, server_port).i32() == VXI_PARAMETER_ERROR

    attempted = []

    def reject_connection(*args, **kwargs):
        attempted.append((args, kwargs))
        raise AssertionError("SRQ callback attempted an outbound connection")

    monkeypatch.setattr(
        "scpi_emulator.vxi11_transport.socket.create_connection",
        reject_connection,
    )
    server.instrument.process_command("*ESE 1")
    server.instrument.process_command("*SRE 32")
    operation = server.instrument.begin_operation("sweep")
    server.instrument.process_command("*OPC")
    operation.complete()
    time.sleep(0.05)
    assert attempted == []
    assert server._interrupt_target is None


def test_dashboard_control_uses_vxi11_session_lock(running_vxi11) -> None:
    server = running_vxi11
    assert server.execute_control_command("SYST:VERS?") == "1999.0"
    channel = CoreChannel(server.host, server.port)
    try:
        assert create_link(channel)[0] == VXI_SUCCESS
        with pytest.raises(RuntimeError, match="active client session"):
            server.execute_control_command("*IDN?")
    finally:
        channel.close()

    def dashboard_available() -> bool:
        try:
            return server.execute_control_command("SYST:VERS?") == "1999.0"
        except RuntimeError:
            return False

    wait_until(dashboard_available)


def test_rpc_records_join_fragments_and_reject_truncation() -> None:
    server_socket, client = socket.socketpair()
    try:
        client.sendall(struct.pack("!I", 3) + b"abc" + struct.pack("!I", 0x80000000 | 3) + b"def")
        assert receive_record(server_socket) == b"abcdef"
        client.sendall(struct.pack("!I", 4) + b"xy")
        client.close()
        with pytest.raises(XdrError, match="truncated RPC record"):
            receive_record(server_socket)
    finally:
        server_socket.close()
        client.close()


def test_rpc_record_survives_a_timeout_between_fragments() -> None:
    server_socket, client = socket.socketpair()
    server_socket.settimeout(0.05)
    result: dict[str, bytes | None] = {}

    def read() -> None:
        result["record"] = receive_record(server_socket, resume_on_timeout=True)

    thread = threading.Thread(target=read)
    thread.start()
    try:
        client.sendall(struct.pack("!I", 3) + b"abc")
        time.sleep(0.12)
        client.sendall(struct.pack("!I", 0x80000000 | 3) + b"def")
        thread.join(1)
        assert result["record"] == b"abcdef"
    finally:
        client.close()
        server_socket.close()
        thread.join(1)


def test_real_pyvisa_instr_query_clear_trigger_and_serial_poll() -> None:
    pyvisa = pytest.importorskip("pyvisa")
    instrument = SCPIInstrument("PyVISA Test", "pyvisa_test")
    instrument.add_command("VOLT (.+)", "OK", "range:0,10")
    instrument.add_command("VOLT?", "5")
    instrument.link_stateful_commands()
    server = VXI11Server(instrument, portmapper_port=0)
    assert server.start()
    manager = pyvisa.ResourceManager("@py")
    resource = None
    try:
        resource = manager.open_resource(f"TCPIP0::127.0.0.1,{server.port}::inst0::INSTR")
        resource.timeout = 2000
        assert resource.query("*IDN?").startswith("SCPI_Emulator,PyVISA Test,pyvisa_test,")

        resource.write("VOLT 7.5")
        assert resource.read().strip() == "OK"
        resource.clear()
        assert resource.query("VOLT?").strip() == "7.5"

        instrument.status.set_service_request_enable(4)
        instrument.error_queue.push(-113, "serial poll")
        assert resource.read_stb() == 68

        instrument.acquisition.set_trigger_source(TriggerSource.BUS)
        instrument.acquisition.initiate()
        resource.assert_trigger()
    finally:
        if resource is not None:
            resource.close()
        manager.close()
        server.stop()


def test_native_pyvisa_opc_drives_vxi11_service_request() -> None:
    pyvisa = pytest.importorskip("pyvisa")
    try:
        manager = pyvisa.ResourceManager()
    except OSError:
        pytest.skip("a native VISA library is not installed")
    if type(manager.visalib).__module__.startswith("pyvisa_py"):
        manager.close()
        pytest.skip("native VISA is not available")

    instrument = SCPIInstrument("Native VISA SRQ", "native_visa_srq")
    server = VXI11Server(instrument, portmapper_port=111)
    if not server.start():
        manager.close()
        pytest.skip("standard RPC portmapper port 111 is unavailable")
    resource = None
    try:
        resource = manager.open_resource("TCPIP0::127.0.0.1::inst0::INSTR")
        resource.timeout = 2000
        resource.enable_event(
            pyvisa.constants.EventType.service_request,
            pyvisa.constants.EventMechanism.queue,
        )
        resource.write("*ESE 1")
        resource.write("*SRE 32")
        operation = instrument.begin_operation("native VISA sweep")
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
