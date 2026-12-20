[bifrost]
db_path = <string>
* Full path to the Bifrost logs.db SQLite file. Opened read only.
* The user that runs Splunk needs read access to it and to its -wal and -shm files.
* Leave blank if using PostgreSQL

pg_host = <string>
* PostgreSQL host, for example localhost or db.example.com
* If set, the PostgreSQL backend is used instead of SQLite

pg_port = <integer>
* PostgreSQL port. Default: 5432

pg_database = <string>
* PostgreSQL database name. Default: bifrost

pg_user = <string>
* PostgreSQL username. SELECT on the logs table is enough

pg_password = <string>
* DEPRECATED. Plain-text password from 0.3.7 and older, used only when no
  encrypted password is stored. Save the setup page once to move the password
  to storage/passwords and blank this setting

batch_size = <integer>
* Max records per poll. Default: 500

index = <string>
* Ignored. Set index in inputs.conf (the setup page does this)

interval = <integer>
* Ignored. Set interval in inputs.conf (the setup page does this)
