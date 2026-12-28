# Command Examples

All commands print one YAML document and exit with the shared code for its `reason`.

## Send

```bash
herdr_send.py prompt worker "Review the change in the open merge request." --from captain@demo
herdr_send.py prompt worker@demo "Which option do you prefer?" --from captain@demo --reply
herdr_send.py prompt w1:p2 "Please continue." --from captain@demo --wait 30
herdr_send.py prompt worker --file message.txt --from captain@demo
printf '%s' "text" | herdr_send.py prompt worker - --from captain@demo
herdr_send.py prompt worker "Run again." --from captain@demo --again
herdr_send.py prompt worker "/name builder" --no-header
herdr_send.py prompt worker "text" --from captain@demo --dry-run
```

A service outside herdr names itself and says so:

```bash
herdr_send.py prompt worker "Status check." --external-caller --from monitor@demo
```

## Check

```bash
herdr_send.py check worker
herdr_send.py check worker --wait 20 --interval 2
```

## Shell Panes

```bash
herdr_send.py run w1:p5 "ls -la"
```

## Saved Messages

```bash
herdr_send.py pending list
herdr_send.py pending list worker --all
herdr_send.py pending list --from captain
herdr_send.py pending drop 20270115T030000-0500
herdr_send.py pending drop --target worker --all
```

## Help

```bash
herdr_send.py --help
herdr_send.py prompt --help
herdr_send.py help exit-codes
herdr_send.py help exit-codes refused_retryable
```
