"""Model Context Protocol (MCP) server for devklean.

The server lets AI agents scan, explain and analyze development artifacts, and
move them to the trash, through the same internals the CLI uses. Install it
with the optional extra::

    pip install "devklean[mcp]"

and start it over stdio with ``devklean-mcp``.

Only :mod:`devklean.mcp.server` imports the MCP SDK. The scoping, scan registry
and adapter modules are plain Python so they can be tested on every interpreter
devklean supports, including those the SDK does not.
"""
