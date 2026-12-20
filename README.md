# TA LLM Gateway (TA-llmgateway)

Splunk add-on for LLM gateway traffic. It collects and normalizes requests from **Bifrost** and **LiteLLM** into one set of `llmgateway_*` fields for observability, security detection and auditing.

**Version:** 0.3.8 (2026-12-20)
**Compatibility:** Tested on Splunk Enterprise 10.6.2. Vetted for Splunk Cloud with AppInspect only, not run on a live Splunk Cloud stack. The PostgreSQL backend needs Splunk's Python 3.9 or later, which is the default from Splunk 9.3 on. It was also run under Splunk's Python 3.9, but not on a Splunk 9 server.
**License:** MIT. The bundled PostgreSQL driver (pg8000 and its dependencies, in `bin/lib`) keeps its own MIT, MIT-0, BSD and Apache licenses.
**Author:** Rod Soto

| Gateway | How it gets in | Sourcetype |
|---|---|---|
| Bifrost | Scripted input polls Bifrost's SQLite or PostgreSQL log store | `llmgateway:bifrost` |
| LiteLLM | Callback pushes each request to HTTP Event Collector | `llmgateway:litellm` |

## Install

1. Create the index `llmgateway` (the add-on does not create it).
2. Install the package with **Apps > Manage Apps > Install app from file** and restart Splunk. Install it on the indexers or heavy forwarder that parse the data, and on the search heads.
3. **Bifrost:** open **TA LLM Gateway > Setup** as an admin on the host that can reach the log store, fill in SQLite or PostgreSQL, set **Input Status** to **Enabled**, and save. SQLite: the user that runs Splunk needs read access to `logs.db` and to its `-wal` and `-shm` files. PostgreSQL: a user with `SELECT` on the `logs` table is enough.
4. **LiteLLM:** follow [README/litellm_setup.md](TA-llmgateway/README/litellm_setup.md).

## Screenshots

Splunk Enterprise 10.6.2 with made-up sample data.

**Setup page**

<img src="docs/screenshots/setup.png" alt="Setup page with the SQLite, PostgreSQL and collection settings, after a successful save" width="720">

**Requests, tokens and cost by gateway, provider and model**

![Search results: one row per gateway, provider and model with request count, tokens and cost](docs/screenshots/usage.png)

**Prompt injection attempts across both gateways**

![Search results: prompts that contain "ignore previous instructions", with user, client IP, model and response](docs/screenshots/prompt-injection.png)

**Errors by gateway and model**

![Search results: error messages with a count for each gateway and model](docs/screenshots/errors.png)

## Fields

| Field | Bifrost | LiteLLM |
|---|---|---|
| `llmgateway_gateway`, `_model`, `_provider`, `_provider_type`, `_status`, `_call_type`, `_stream` | yes | yes |
| `llmgateway_input_prompt`, `_system_prompt`, `_output_text`, `_tool_calls` | yes | yes |
| `llmgateway_tokens_input`, `_tokens_output`, `_tokens_total`, `_cost_total`, `_latency_ms`, `_finish_reason` | yes | yes |
| `llmgateway_user`, `_team`, `_key_name`, `_session_id`, `_requester_ip`, `_user_agent` | yes | yes |
| `llmgateway_error_flag`, `_error_message`, `_has_tools`, `_has_system`, `_hour_of_day`, `_day_of_week` | yes | yes |
| `llmgateway_customer`, `_virtual_key`, `_routing_rule`, `_retries`, `_large_payload`, `_prompt_name` | yes | |
| `llmgateway_model_group`, `_deployment`, `_api_base`, `_call_id`, `_trace_id`, `_route` | | yes |

`llmgateway_input_prompt` is the newest user message of the request. `llmgateway_hour_of_day` uses the search head's time zone.

## Privacy

Prompts and responses are indexed in full so they stay searchable. Nothing is masked by default. These Bifrost columns are never sent: raw and passthrough request and response bodies, `redaction_mapping` (it reverses Bifrost's own redaction), and embedding, speech and image output.

## Example searches

```
index=llmgateway | stats count, sum(llmgateway_tokens_total) as tokens, sum(llmgateway_cost_total) as cost by llmgateway_gateway, llmgateway_provider, llmgateway_model
```

```
index=llmgateway "ignore previous instructions" | table _time, llmgateway_gateway, llmgateway_user, llmgateway_requester_ip, llmgateway_model, llmgateway_input_prompt, llmgateway_output_text
```

```
index=llmgateway tag=error | stats count by llmgateway_gateway, llmgateway_model, llmgateway_error_message
```

## Troubleshooting

The Bifrost input logs every poll: `index=_internal source=*ta_llmgateway.log`.

| Message | Meaning |
|---|---|
| `no db_path or pg_host configured` | Save the setup page |
| `unable to open database file` | Wrong path, or the Splunk user cannot read the file or its folder |
| `attempt to write a readonly database` | Bifrost is stopped and the Splunk user cannot write to the folder of `logs.db`. It works again when Bifrost runs |
| `held=N` | N requests are still running in Bifrost. They are sent when they finish, or after 5 minutes |
| `Can't create a connection to host` | PostgreSQL cannot be reached from the Splunk host |
| `no stored PostgreSQL password` | Enter the password on the setup page |

A Bifrost request that is written to the log store more than 10 minutes after its `created_at` is not collected.

## Upgrade from 0.3.7

See [README/CHANGELOG.md](TA-llmgateway/README/CHANGELOG.md). Open the setup page, check that **Input Status** is **Enabled**, and save once. This also moves a plain-text PostgreSQL password to encrypted storage. Replace your copy of `custom_callbacks.py` on the LiteLLM host.
