# Run a shell command via gcode
#
# Copyright (C) 2019  Eric Callahan <arksine.code@gmail.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import os
import shlex
import subprocess
import logging


class ShellCommand:
    READ_SIZE = 4096

    def __init__(self, config):
        self.name = config.get_name().split()[-1]
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        cmd = config.get("command")
        cmd = os.path.expanduser(cmd)
        self.command = shlex.split(cmd)
        self.timeout = config.getfloat("timeout", 2.0, above=0.0)
        self.verbose = config.getboolean("verbose", True)
        self.proc_fd = None
        self.partial_output = ""
        self.gcode.register_mux_command(
            "RUN_SHELL_COMMAND",
            "CMD",
            self.name,
            self.cmd_RUN_SHELL_COMMAND,
            desc=self.cmd_RUN_SHELL_COMMAND_help,
        )

    def _process_output(self, eventtime):
        if self.proc_fd is None:
            return
        try:
            data = os.read(self.proc_fd, self.READ_SIZE)
        except BlockingIOError:
            return
        if not data:
            self.printer.get_reactor().unregister_fd(self.output_handler)
            self.output_handler = None
            self.proc_fd = None
            return
        data = self.partial_output + data.decode(errors="replace")
        if "\n" not in data:
            if len(data) >= self.READ_SIZE:
                self.gcode.respond_info(data)
                self.partial_output = ""
            else:
                self.partial_output = data
            return
        elif data[-1] != "\n":
            split = data.rfind("\n") + 1
            self.partial_output = data[split:]
            data = data[:split]
        else:
            self.partial_output = ""
        self.gcode.respond_info(data)

    cmd_RUN_SHELL_COMMAND_help = "Run a linux shell command"

    def cmd_RUN_SHELL_COMMAND(self, params):
        gcode_params = params.get("PARAMS", "")
        gcode_params = shlex.split(gcode_params)
        reactor = self.printer.get_reactor()
        try:
            proc = subprocess.Popen(
                self.command + gcode_params,
                stdout=subprocess.PIPE if self.verbose else subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
        except Exception:
            logging.exception("shell_command: Command {%s} failed" % (self.name))
            raise self.gcode.error("Error running command {%s}" % (self.name))
        self.output_handler = None
        try:
            if self.verbose:
                self.proc_fd = proc.stdout.fileno()
                os.set_blocking(self.proc_fd, False)
                self.output_handler = reactor.register_fd(self.proc_fd, self._process_output)
                self.gcode.respond_info("Running Command {%s}..." % self.name)
            eventtime = reactor.monotonic()
            deadline = eventtime + self.timeout
            while proc.poll() is None and eventtime < deadline:
                eventtime = reactor.pause(min(eventtime + 0.05, deadline))
            timed_out = proc.poll() is None
            if timed_out:
                proc.terminate()
                reactor.pause(reactor.monotonic() + 0.10)
            if self.verbose:
                self._process_output(reactor.monotonic())
                if self.partial_output:
                    self.gcode.respond_info(self.partial_output)
                if timed_out:
                    self.gcode.respond_info("Command {%s} timed out" % self.name)
                else:
                    self.gcode.respond_info(
                        "Command {%s} exited with status %d" % (self.name, proc.returncode))
        finally:
            if self.output_handler is not None:
                reactor.unregister_fd(self.output_handler)
                self.output_handler = None
            self.proc_fd = None
            self.partial_output = ""
            if proc.poll() is None:
                proc.kill()
                # Reap asynchronously so a blocked child cannot stall Klipper.
                def reap(eventtime):
                    if proc.poll() is None:
                        return eventtime + 0.10
                    reactor.unregister_timer(reap_timer)
                    return reactor.NEVER
                reap_timer = reactor.register_timer(reap, reactor.monotonic() + 0.10)
            if proc.stdout is not None:
                proc.stdout.close()


def load_config_prefix(config):
    return ShellCommand(config)
