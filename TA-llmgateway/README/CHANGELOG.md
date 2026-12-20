# TA-llmgateway Changelog

## 0.3.8 (2026-12-20)

Tested on Splunk Enterprise 10.6.2. The app ID, sourcetypes and index are unchanged.

### Security
- **Removed the `/TA-llmgateway/setup` REST endpoint.** Any signed-in user, including the
  `user` role, could use it to write arbitrary lines to `inputs.conf`. The setup page never used it
- The PostgreSQL password is stored encrypted (`storage/passwords`) instead of in clear text
- Only `admin` and `sc_admin` can read `ta_llmgateway_settings.conf`
- `custom_callbacks.py` no longer turns off TLS certificate checks for the whole LiteLLM process.
  Checks are on by default for HEC and can be turned off for HEC only
- Bifrost's `redaction_mapping` and passthrough request and response bodies are no longer indexed

### Fixed
- **Setup page did nothing**: Splunk removes inline scripts from Simple XML. The code is now in
  `appserver/static/setup.js`, works on Linux and Windows, and reports failures
- **Bifrost: the newest event was indexed again on every poll**, and slow requests, requests still
  running, and requests with the same `created_at` could be lost or stay incomplete
- **PostgreSQL did not work on Splunk 10**: the bundled driver was built for Python 3.9 only. It is
  replaced by pg8000 1.31.5, which is pure Python and works on Splunk 9 (Python 3.9), Splunk 10, every
  operating system and ARM64. This also clears the AppInspect AArch64 failure
- **`_time` was the time of indexing** for Bifrost and LiteLLM. It is now the request time. The
  LiteLLM `timestamp` was also wrong when the LiteLLM host was not on UTC
- Bifrost: `llmgateway_call_type` was always empty, `llmgateway_has_tools` was always true, and
  `llmgateway_stream` was 0/1, so `llmgateway_streaming_request` never matched
- Bifrost: prompts, responses and tool calls of Responses API requests were missing
- Fields no longer contain the text `null`
- Non-English prompts are indexed as readable text instead of `\uXXXX`
- `llmgateway_provider_type` was never added to events. A lookup that pointed to a missing file is gone
- `llmgateway_ollama` now also matches the provider `ollama_chat`

### Changed
- **`llmgateway_input_prompt` is now the newest user message of a request, not the first.** Requests
  repeat the whole conversation, so later prompts of a chat were never visible
- `custom_callbacks.py` reads its settings from environment variables and no longer blocks LiteLLM
- New fields: `llmgateway_error_message`, `llmgateway_session_id`, and for Bifrost
  `llmgateway_requester_ip` and `llmgateway_user_agent`
- LiteLLM events carry the same `llm`, `gateway`, `error` and `tool-call` tags as Bifrost events
- `sc_admin` has write access
- Added the MIT license
- The Bifrost checkpoint moved to `$SPLUNK_HOME/var/lib/splunk/modinputs/ta_llmgateway`. The old one
  is picked up once, so history is not collected again

### Upgrade notes
- Save the setup page once, and replace `custom_callbacks.py` on the LiteLLM host
- Events indexed by 0.3.7 keep their old `_time` and their duplicates
- Splunk leaves old files in `bin/` on upgrade. `setup_handler.py`, `linux_x86_64` and `windows_x86_64`
  are unused and can be deleted

## 0.3.7

**Fixed:** `llmgateway_finish_reason` was never populated for `sourcetype=llmgateway:bifrost`.
`props.conf` only aliased LiteLLM's raw `finish_reason` field
(`FIELDALIAS-llmgateway_li_finish`); Bifrost's equivalent raw field is named
`stop_reason` and had no alias at all. Added
`FIELDALIAS-llmgateway_finish = stop_reason AS llmgateway_finish_reason` to the
`[llmgateway:bifrost]` stanza so `llmgateway_finish_reason` is now populated
consistently across both gateways without requiring
`coalesce(llmgateway_finish_reason, stop_reason)` in every search.

**Operational note (outside this TA, but affects the same field family):**
If you are ingesting Bifrost events via the `bifrost-hec-shipper` sidecar
container in the `splunk-mcp-llm-siemulator` docker-compose stack (as opposed
to this TA's own bundled `bin/bifrost_logs.py` modular input), be aware that
sidecar script previously shipped `llmgateway_output_text` empty for every
non-streaming chat completion. Root cause: Bifrost's SQLite `logs` table
stores single-turn responses in an `output_message` column (a single
`{"role":"assistant","content":"..."}` object), not `output_history` (a list,
used for multi-turn/streamed responses) -- the sidecar only read the latter.
This TA's own `bin/bifrost_logs.py` (see `flatten_record()`) already handled
this correctly via an `output_message` fallback; the standalone sidecar script
had drifted out of sync with it and has since been patched to match.

**Known caveat (upstream, not fixed by this TA):** `llmgateway_key_name` and
`llmgateway_team` can appear as the literal 4-character string `"null"`
(rather than a true empty/absent field) for LiteLLM events sent without a
named virtual key. This happens because `custom_callbacks.py`'s
`metadata.get("user_api_key_alias", "")` only falls back to `""` when the key
is *absent* from the dict -- LiteLLM's metadata already contains the key set
to Python `None`, so `.get()` returns `None`, which serializes to JSON `null`.
Filter with `field!="null"` in addition to `isnotnull(field)` until all
pre-fix events age out of your retention window.

**AppInspect (precert mode, 4.2.1):** 0 errors, 0 failures. Added
`python.required = 3.13` to the scripted input stanza in `inputs.conf` and the
REST handler stanza in `restmap.conf`, resolving 2 `future_failure` findings
(Python 3.13 compatibility declarations that will become hard failures in a
future AppInspect release). Remaining findings are warnings only, not
failures: `sc_admin` role recommendation for Splunk Cloud in
`metadata/default.meta` (not applicable -- this app has no knowledge objects
needing role ACLs beyond the defaults), false-positive "public IP" matches
inside the bundled compiled psycopg2 binaries (byte patterns in X.509/ASN.1
OID sequences, not real IP addresses), and one placeholder RFC 1918 example
address used as documentation sample text in
`README/ta_llmgateway_settings.conf.spec`.

No other files changed from 0.3.6 -- this release is scoped strictly to the
Bifrost `finish_reason` fix and the two `python.required` additions above.

## 0.3.6

Baseline version.
