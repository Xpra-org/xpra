# This file is part of Xpra.
# Copyright (C) 2018 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import shlex
from typing import Any
from collections.abc import Callable, Sequence

from xpra.net.common import is_connection_closing
from xpra.net.constants import ConnectionMessage
from xpra.net.dispatch import SubsystemPacketHandlers
from xpra.util.signal_emitter import SignalEmitter
from xpra.util.objects import typedict
from xpra.util.env import first_time
from xpra.common import noop
from xpra.os_util import WIN32


class StubSubsystem(SubsystemPacketHandlers, SignalEmitter):
    """
    Base class for server subsystems.
    Defines the default interface methods that each subsystem may override.
    Packet handler registration is shared with the client's `StubClientSubsystem`
    through `SubsystemPacketHandlers`.
    """
    # `_signal_callbacks` and `main_loop` belong to `SignalEmitter`, but it cannot
    # declare them itself (see the note there), so they are declared here, where
    # the slots actually take effect:
    __slots__ = ("__weakref__", "_packet_handlers", "_signal_callbacks", "idle_add", "main_loop",
                 "server", "source_remove", "timeout_add")
    # every concrete subsystem should declare a non-empty PREFIX,
    # used as the key in `Server.subsystems`:
    PREFIX: str = ""

    def __init__(self, server=None):
        # Every subsystem holds a reference to its owning server.
        # Subsystem-local signals (e.g. `audio-initialized`,
        # `display-geometry-changed`) use this instance's SignalEmitter;
        # server-wide GObject signals are accessed via `self.server`.
        self.server = server
        # copy scheduler methods from the server if it provides them, GLib otherwise.
        # (unlike the client, subsystems are always constructed with a server,
        # so the case that matters here is a stand-in that has no scheduler)
        source = server
        if not server or not hasattr(server, "idle_add"):
            from xpra.util.glib_scheduler import GLibScheduler
            source = GLibScheduler
        self.idle_add: Callable = source.idle_add
        self.timeout_add: Callable = source.timeout_add
        self.source_remove: Callable = source.source_remove
        self._packet_handlers = {}
        SignalEmitter.__init__(self)

    def get_main_loop(self):
        return getattr(self.server, "main_loop", None)

    def _lookup_server_source(self, proto):
        return self.server.get_server_source(proto)

    def get_server_source(self, proto, subsystem_type: type | None = None):
        """
        The per-protocol client source, or `None`.

        When `subsystem_type` is given, only return the source if it is an instance of it.
        A per-client source is assembled from just the mixins that client negotiated
        (see `get_needed_based_classes`), so a subsystem's packet handler can be
        registered server-side (its feature is enabled) while the matching source mixin
        was not enabled for this particular connection: dispatching to a method of the
        absent mixin would raise `AttributeError`, so warn once and drop the packet instead.
        """
        ss = self._lookup_server_source(proto)
        if ss is not None and subsystem_type is not None and not isinstance(ss, subsystem_type):
            if first_time(f"{self.PREFIX}-source-missing"):
                from xpra.log import Logger
                Logger("server").warn(
                    "Warning: ignoring %r packet, this client did not enable the %r subsystem",
                    self.PREFIX, self.PREFIX,
                )
            return None
        return ss

    def get_subsystem(self, name: str):
        """ look up a peer subsystem on the owning server """
        return self.server.subsystems.get(name)

    @property
    def network(self):
        """ the `network` subsystem, which owns the sockets and the connections """
        return self.server.subsystems.get("network")

    def get_sources_by_type(self, subsystem_type=object, exclude=None):
        """ delegate to the server's typed source iterator """
        from xpra.server.common import get_sources_by_type
        return get_sources_by_type(self.server, subsystem_type, exclude)

    def is_readonly(self, proto=None) -> bool:
        if getattr(self.server, "readonly", False):
            return True
        if proto is None:
            return False
        if ss := self.get_server_source(proto):
            return bool(getattr(ss, "effective_readonly", lambda: False)())
        return is_connection_closing(proto)

    def setting_changed(self, setting: str, value: Any) -> None:
        """ broadcast a server setting change to all connected clients """
        self.server.setting_changed(setting, value)

    def add_client_setting(self, setting: str, getter: str, apply: Callable[[Any, Any], None]) -> None:
        """
        Register a setting that clients are allowed to change using the
        `setting-change` packet, on the `setting` subsystem.
        (see `SettingsServer.add_client_setting`)
        """
        if settings := self.get_subsystem("setting"):
            settings.add_client_setting(setting, getter, apply)

    def init(self, opts) -> None:
        """
        Initialize this instance with the options given.
        Options are usually obtained by parsing the command line,
        or using a default configuration object.
        """

    def init_state(self) -> None:
        """
        Initialize state attributes.
        """

    def early_setup(self) -> None:
        """
        Called on all subsystems before any `setup()`, and before the server process is confined:
        start the external processes here, since they would otherwise inherit the Landlock policy.
        """

    def setup(self) -> None:
        """
        After initialization, prepare to run.
        """

    def get_landlock_paths(self) -> dict[str, Sequence[str]]:
        """
        The paths this subsystem needs to access once the server is confined,
        ie: `{"write": [...], "read": [...], "socket": [...]}`, see `enforce_landlock`.
        Landlock rules can only be attached to existing paths, so create them here if needed.
        """
        return {}

    def cleanup(self) -> None:
        """
        Free up any resources.
        """

    def late_cleanup(self, stop=True) -> None:
        """
        Free up any resources, after main cleanup.
        `stop` is set to True when we are meant to stop all subprocesses we are responsible for.
        (ie: `Xvfb` and such)
        """

    def get_caps(self, _source) -> dict[str, Any]:
        """
        Capabilities provided by this subsystem.
        """
        return {}

    def get_server_features(self, _source) -> dict[str, Any]:
        """
        Features provided by this subsystem.
        (the difference with capabilities is that those will only
        be returned if the client requests 'features')
        """
        return {}

    def get_info(self, _proto) -> dict[str, Any]:
        """
        Runtime information on this subsystem, includes state and settings.
        Somewhat overlaps with the capabilities and features,
        but the data is returned in a structured format. (ie: nested dictionaries)
        """
        return {}

    def get_ui_info(self, _proto, **kwargs) -> dict[str, Any]:
        """
        Runtime information on this subsystem,
        unlike get_info() this method will be called
        from the UI thread.
        """
        return {}

    def init_packet_handlers(self) -> None:
        """
        Register the packet types that this subsystem can handle:
        the methods decorated with `@packet_handler`.
        """
        self.register_packet_handlers()

    def parse_hello(self, ss, caps: typedict) -> str | ConnectionMessage:
        """
        Parse capabilities from a new connection.
        """
        return ""

    def add_new_client(self, ss, c: typedict) -> None:
        """
        A new client is being handled, take any action needed.
        """

    def send_initial_data(self, ss) -> None:
        """
        A new connection has been accepted, send initial data.
        """

    def cleanup_protocol(self, protocol) -> None:
        """
        Cleanup method for a specific connection.
        (to clean up / free up resources associated with a specific client or connection)
        """

    def get_child_env(self) -> dict[str, str]:
        # Subsystems contribute *additions* to the child env. The base
        # implementation in `ServerCore` seeds the result with a filtered
        # `os.environ`, then merges subsystem contributions via `dispatch.merge`.
        return {}

    def get_full_child_command(self, cmd, _use_wrapper: bool = True) -> list[str]:
        # make sure we have it as a list:
        if isinstance(cmd, (list, tuple)):
            return list(cmd)
        if WIN32:  # pragma: no cover
            return [cmd]
        return shlex.split(str(cmd))

    def args_control(self, name: str, descr: str, **kwargs) -> None:
        """
        Register an args-style control command on the `control` subsystem.
        The `control_command_X` implementation is looked up on `self` (the
        subsystem that owns the command), not on the server.
        """
        control = self.get_subsystem("control")
        if not control:
            return
        run = getattr(self, "control_command_%s" % name.replace("-", "_"), noop)
        if not run:
            from xpra.log import Logger
            Logger("util").warn("Warning: control command %r not found on %s", name, self)
            return
        kwargs["run"] = run
        from xpra.net.control.common import add_args_control_command
        add_args_control_command(control, name, descr, **kwargs)

    def add_control_command(self, name: str, control) -> None:
        """ register a control command on the `control` subsystem """
        if control_subsystem := self.get_subsystem("control"):
            control_subsystem.add_control_command(name, control)
