# Push Setups

## Overview

Setup offers these ways to receive `urgent_push` alerts when the policy sets none, and helps the user test one.
Setups are listed in a fixed order; none is preferred.

## How the Command Runs

- `urgent_push` is an argv list.
  The daemon runs it without a shell and appends the alert text as the last argument, so the argv must take the message last.
- The same command sends every urgent alert and every emergency.
  The daemon sets `FLEET_ALERT_LEVEL` to `emergency` or `urgent` in the command's environment, and each wrapper below maps it to the service's priority.
- Never put a token, webhook URL, or password in the policy; a meta repository tracks it by default.
  The argv calls a wrapper script, or the tool reads its own configuration, and the secret sits in `$XDG_CONFIG_HOME/agent-fleet/push.env`, which is never tracked.
- Create that file with mode 600, one `NAME=value` per line.
  Each wrapper script below starts with `. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"`, lives in the same folder, and is made executable.
  The argv names the script by absolute path, because no shell expands `~` or variables; write `<config-dir>` below as the full path of `$XDG_CONFIG_HOME` (default `~/.config`).
- Each test command sends one message by hand; run it before setting the policy.

## `ntfy`

Open source; use ntfy.sh or self-host; apps for Android, iOS, and web; the topic name acts as the password on ntfy.sh, so choose a long random one.
Server address and login go in the `ntfy` client configuration file, not the policy.
Script `push-ntfy.sh`:

```sh
#!/bin/sh
case "$FLEET_ALERT_LEVEL" in emergency) p=urgent ;; *) p=high ;; esac
exec ntfy publish --priority "$p" my-long-random-topic "$1"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-ntfy.sh]
```

Emergency priority: `urgent` (5); urgent alerts use `high` (4).
Test: `FLEET_ALERT_LEVEL=emergency push-ntfy.sh "test alert"`.

## Gotify

Open source, self-hosted only; Android app and web.
Set `GOTIFY_URL` and `GOTIFY_TOKEN` in the environment file.
Script `push-gotify.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in emergency) p=10 ;; *) p=8 ;; esac
curl -fsS -F "title=Fleet alert" -F "priority=$p" -F "message=$1" \
  "$GOTIFY_URL/message?token=$GOTIFY_TOKEN"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-gotify.sh]
```

Emergency priority: 10 for an emergency, 8 for an urgent alert.
Test: `FLEET_ALERT_LEVEL=emergency push-gotify.sh "test alert"`.

## Pushover

Hosted, paid after a trial (one-time fee per platform); Android, iOS, and desktop.
Set `PUSHOVER_TOKEN` (application token) and `PUSHOVER_USER` in the environment file.
Script `push-pushover.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in
  emergency) p=2; extra='--form-string retry=60 --form-string expire=3600' ;;
  *) p=1; extra= ;;
esac
# shellcheck disable=SC2086
curl -fsS \
  --form-string "token=$PUSHOVER_TOKEN" --form-string "user=$PUSHOVER_USER" \
  $extra --form-string "priority=$p" \
  --form-string "message=$1" https://api.pushover.net/1/messages.json
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-pushover.sh]
```

Emergency priority: `priority=2` for an emergency, which repeats every `retry` seconds until acknowledged or `expire` passes; `priority=1` for an urgent alert.
Test: `FLEET_ALERT_LEVEL=emergency push-pushover.sh "test alert"`.

## Apprise

Open source command line tool that sends to many services (chat, email, push) from one configuration file; install with `pip install apprise`.
Put the service URLs, which are secrets, in `apprise.yml` in the untracked folder, and tag them `emergency` or `urgent` as the service allows.
Script `push-apprise.sh`:

```sh
#!/bin/sh
case "$FLEET_ALERT_LEVEL" in emergency) t=failure ;; *) t=warning ;; esac
exec apprise --config <config-dir>/agent-fleet/apprise.yml --notification-type "$t" --title "Fleet alert" --body "$1"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-apprise.sh]
```

Emergency priority: the notification type `failure` for an emergency and `warning` for an urgent alert; Apprise passes it to services that use it, and a service-specific priority goes in that service's URL.
Test: `FLEET_ALERT_LEVEL=emergency push-apprise.sh "test alert"`.
Apprise also posts to Microsoft Teams workflows webhooks, as an alternative to the Teams script below.

## Email

Works with any mail provider; delivery is slower and gets lost in inboxes, so it suits a second channel.
Needs a working `mail` command (a local mail transfer agent or a relay).
Set `PUSH_EMAIL_TO` in the environment file.
Script `push-email.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in emergency) pre="[EMERGENCY]"; x=1 ;; *) pre="[URGENT]"; x=2 ;; esac
printf '%s\n' "$1" | mail -s "$pre Fleet alert" -a "X-Priority: $x" "$PUSH_EMAIL_TO"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-email.sh]
```

Emergency priority: the subject prefix `[EMERGENCY]` or `[URGENT]`, plus an `X-Priority` header (1 or 2); mail clients decide what to do with the header.
Test: `FLEET_ALERT_LEVEL=emergency push-email.sh "test alert"`.

## Slack

Hosted chat, free tier; incoming webhook per channel; needs `jq` and `curl`.
Set `SLACK_WEBHOOK_URL` in the environment file; the URL is a secret.
Script `push-slack.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in emergency) pre="EMERGENCY: " ;; *) pre="URGENT: " ;; esac
jq -n --arg t "$pre$1" '{text: $t}' | curl -fsS -H 'Content-Type: application/json' -d @- "$SLACK_WEBHOOK_URL"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-slack.sh]
```

Emergency priority: none; the text starts with `EMERGENCY:` or `URGENT:`.
Test: `FLEET_ALERT_LEVEL=emergency push-slack.sh "test alert"`.

## Discord

Hosted chat, free; webhook per channel; needs `jq` and `curl`.
Set `DISCORD_WEBHOOK_URL` in the environment file; the URL is a secret.
Script `push-discord.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in emergency) pre="EMERGENCY: " ;; *) pre="URGENT: " ;; esac
jq -n --arg t "$pre$1" '{content: $t}' | curl -fsS -H 'Content-Type: application/json' -d @- "$DISCORD_WEBHOOK_URL"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-discord.sh]
```

Emergency priority: none; the text starts with `EMERGENCY:` or `URGENT:`.
Test: `FLEET_ALERT_LEVEL=emergency push-discord.sh "test alert"`.

## Microsoft Teams

Hosted chat from Microsoft.
Microsoft retired the old Office 365 connector incoming webhooks; the current route is a Teams Workflows (Power Automate) flow, "Post to a channel when a webhook request is received", which gives a webhook URL that accepts a JSON POST.
Microsoft has changed this route before and may change it again; check the current Teams documentation if the steps below fail.
Set `TEAMS_WEBHOOK_URL` in the environment file; the flow URL is a secret.
Script `push-teams.sh`:

```sh
#!/bin/sh
. "${XDG_CONFIG_HOME:-$HOME/.config}/agent-fleet/push.env"
case "$FLEET_ALERT_LEVEL" in emergency) pre="EMERGENCY: " ;; *) pre="URGENT: " ;; esac
jq -n --arg t "$pre$1" '{type: "message", attachments: [{contentType: "application/vnd.microsoft.card.adaptive", content: {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", type: "AdaptiveCard", version: "1.4", body: [{type: "TextBlock", text: $t, wrap: true}]}}]}' \
  | curl -fsS -H 'Content-Type: application/json' -d @- "$TEAMS_WEBHOOK_URL"
```

```yaml
urgent_push: [<config-dir>/agent-fleet/push-teams.sh]
```

Emergency priority: none; the text starts with `EMERGENCY:` or `URGENT:`.
Test: `FLEET_ALERT_LEVEL=emergency push-teams.sh "test alert"`.
