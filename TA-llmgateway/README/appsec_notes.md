# Splunkbase AppInspect Compliance Notes

## Logging
- bifrost_logs.py uses Python's logging module writing to
  $SPLUNK_HOME/var/log/splunk/ta_llmgateway.log (RotatingFileHandler).
- No operational messages are written to stderr. Only Splunk-bound events go to stdout.

## Bundled third-party libraries
- bin/lib holds the PostgreSQL driver and its dependencies, unmodified wheels from PyPI. All are pure
  Python: no compiled files. They are loaded only by the PostgreSQL backend.
  - pg8000 1.31.5 (BSD 3-Clause)
  - scramp 1.4.6 (MIT No Attribution)
  - asn1crypto 1.5.1 (MIT)
  - python-dateutil 2.9.0.post0 (Apache 2.0 / BSD 3-Clause)
  - six 1.17.0 (MIT)
- TLS to PostgreSQL is used when the server offers it. The server certificate is not checked.

## Setup page and credentials
- The setup page (appserver/static/setup.js) uses only Splunk's standard REST endpoints, so
  Splunk's own capabilities apply. The add-on has no custom REST handler.
- The PostgreSQL password is kept in storage/passwords. bifrost_logs.py reads it with the session
  key that Splunk passes on stdin (passAuth).

## Scripted input
- bin/bifrost_logs.py uses only the Splunk-bundled sqlite3 for the default backend.
- Reads a local database file path supplied by the administrator via the setup page.
- No outbound network connections in the SQLite path.

## Network behaviour
- SQLite backend: local file reads only.
- PostgreSQL backend: connects only to the admin-configured PG host.
- LiteLLM (README/custom_callbacks.py) runs OUTSIDE Splunk on the LiteLLM host and
  pushes to Splunk HEC. It is reference material, not executed by Splunk.

## Reference callback TLS note
- README/custom_callbacks.py verifies the Splunk certificate by default. SPLUNK_HEC_CA_FILE adds a
  private CA. SPLUNK_HEC_VERIFY_TLS=false skips the check for HEC connections only.
