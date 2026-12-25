#!/usr/bin/env python3
# This file is part of Xpra.
# Copyright (C) 2019 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

import os
import sys

from xpra.auth.sqlauthbase import SQLAuthenticator, DatabaseUtilBase, run_dbutil
from xpra.auth.sys_auth_base import log


def db_from_uri(uri: str):
    from sqlalchemy import create_engine  # pylint: disable=import-outside-toplevel
    # we use plain SQL strings, with the database driver's own parameter style:
    return create_engine(uri).raw_connection()


class Authenticator(SQLAuthenticator):

    __slots__ = ("db", "uri")

    def __init__(self, **kwargs):
        self.db = None
        self.uri = kwargs.pop("uri", None)
        super().__init__(**kwargs)
        if not self.uri:
            raise ValueError("sql authentication requires a database `uri`")

    def db_cursor(self, sql: str, *sqlargs):
        # keep a reference to the connection so that it doesn't get garbage collected just yet
        # (not all the drivers allow us to store it in the cursor):
        self.db = db_from_uri(self.uri)
        cursor = self.db.cursor()
        cursor.execute(sql, sqlargs)
        log("db_cursor(%s)=%s", sqlargs, cursor)
        return cursor

    def __repr__(self):
        return "sql"


class SQLDatabaseUtil(DatabaseUtilBase):

    __slots__ = ()

    def __init__(self, uri):
        super().__init__(uri)
        self.param = os.environ.get("PARAMSTYLE", "%s")

    def exec_database_sql_script(self, cursor_cb, sql: str, *sqlargs):
        db = db_from_uri(self.uri)
        cursor = db.cursor()
        log("%s.execute%s", cursor, (sql, sqlargs))
        cursor.execute(sql, *sqlargs)
        if cursor_cb:
            cursor_cb(cursor)
        db.commit()
        return cursor

    def get_authenticator_class(self) -> type:
        return Authenticator


def main(argv: list[str]) -> int:
    return run_dbutil(SQLDatabaseUtil, "databaseURI", argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
