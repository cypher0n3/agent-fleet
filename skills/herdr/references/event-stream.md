# Event Stream

`scripts/herdr_lib/events.py` follows herdr's lifecycle events over its Unix socket.
A seat watcher imports it; a poll of `herdr agent list` is the fallback when the stream fails.

```python
from herdr_lib import events

stream = events.subscribe(events.socket_path(environ, home))
event = stream.next(timeout=30)   # a dict, or None when nothing arrived in time
stream.close()
```

- The socket is `HERDR_SOCKET_PATH`, else `$XDG_CONFIG_HOME/herdr/herdr.sock`, else `~/.config/herdr/herdr.sock`.
- `subscribe(path, types)` sends one `events.subscribe` request for `types` (default `SEAT_EVENTS`) and waits for the acknowledgement.
- Events are one JSON object per line; a line over 1 MiB, a line that is not an object, a closed socket, or a refused subscription raises `EventStreamError`.
- `EventStreamError` is the error code `event_stream_error` with the remedy to poll `herdr agent list` and subscribe again.
- herdr has no `agent_started` event; `pane.agent_detected` stands in for it.
