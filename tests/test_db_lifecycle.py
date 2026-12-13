"""WAL stays open across transactions without changing durability or reader isolation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import test_app
import app as a


class DatabaseLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite3'
        with sqlite3.connect(self.path) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE entries(id INTEGER PRIMARY KEY,value TEXT)')
        connection.close()

    def write(self, value):
        with a.db() as connection:
            connection.execute('INSERT INTO entries(value) VALUES (?)', (value,))

    def test_committed_rows_remain_readable_between_connections(self):
        async def run():
            async with a.lifespan(a.app):
                self.write('committed')
                self.assertTrue(Path(str(self.path) + '-wal').exists())
                with a.db() as connection:
                    self.assertEqual(connection.execute('SELECT value FROM entries').fetchone()[0], 'committed')
                    self.assertEqual(connection.execute('PRAGMA synchronous').fetchone()[0], 2)
                    self.assertEqual(connection.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertFalse(Path(str(self.path) + '-wal').exists())

        with patch.object(a, 'DB', self.path):
            asyncio.run(run())

    def test_keeper_does_not_hold_a_snapshot_or_prevent_checkpoint(self):
        async def run():
            async with a.lifespan(a.app):
                self.write('checkpoint')
                with a.db() as connection:
                    result = connection.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                    self.assertEqual(tuple(result), (0, 0, 0))
                    self.assertEqual(connection.execute('PRAGMA wal_autocheckpoint').fetchone()[0], 1000)

        with patch.object(a, 'DB', self.path):
            asyncio.run(run())

    def test_failed_transaction_is_rolled_back_and_next_writer_works(self):
        async def run():
            async with a.lifespan(a.app):
                with self.assertRaises(ValueError):
                    with a.db() as connection:
                        connection.execute("INSERT INTO entries(value) VALUES ('discarded')")
                        raise ValueError('abort this transaction')
                self.write('kept')
                with a.db() as connection:
                    self.assertEqual([row[0] for row in connection.execute('SELECT value FROM entries')], ['kept'])

        with patch.object(a, 'DB', self.path):
            asyncio.run(run())

    def test_parallel_writers_use_independent_connections(self):
        async def run():
            async with a.lifespan(a.app):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(self.write, map(str, range(16))))
                with a.db() as connection:
                    self.assertEqual(connection.execute('SELECT count(*) FROM entries').fetchone()[0], 16)
                    self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

        with patch.object(a, 'DB', self.path):
            asyncio.run(run())
