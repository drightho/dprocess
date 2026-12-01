// Package store owns the SQLite database: opening, migrations and queries.
package store

import (
	"context"
	"database/sql"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"sort"
	"strings"

	_ "modernc.org/sqlite" // pure-Go SQLite driver
)

//go:embed migrations/*.sql
var migrationFS embed.FS

// Store wraps the database handle.
type Store struct {
	DB *sql.DB
}

// Open opens (creating if needed) the SQLite database at path and applies
// pending migrations. Use ":memory:" for tests.
func Open(path string) (*Store, error) {
	dsn := path
	if path == ":memory:" {
		dsn = "file::memory:?mode=memory&cache=shared"
	}
	sep := "?"
	if strings.Contains(dsn, "?") {
		sep = "&"
	}
	dsn += sep + "_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)"

	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("open database: %w", err)
	}
	// SQLite allows one writer; a single connection avoids SQLITE_BUSY and
	// keeps in-memory databases coherent.
	db.SetMaxOpenConns(1)
	if err := db.Ping(); err != nil {
		db.Close()
		return nil, fmt.Errorf("ping database: %w", err)
	}
	s := &Store{DB: db}
	if err := s.migrate(); err != nil {
		db.Close()
		return nil, err
	}
	return s, nil
}

// nowSQL is the SQL expression for the current UTC time in the format used by
// every created_at/updated_at column.
const nowSQL = `strftime('%Y-%m-%dT%H:%M:%fZ','now')`

// recordHistory appends a state_history row for an epic or story inside tx.
func recordHistory(tx *sql.Tx, entityType string, id int64, from, to, reason, actor string) error {
	_, err := tx.Exec(`INSERT INTO state_history(entity_type, entity_id, from_state, to_state, reason, actor)
		VALUES (?, ?, ?, ?, ?, ?)`, entityType, id, from, to, reason, actor)
	return err
}

// setState writes a new state (and updated_at) to an epic or story row inside
// tx. table is a fixed name chosen by the callers, never user input.
func setState(tx *sql.Tx, table string, id int64, to string) error {
	_, err := tx.Exec(`UPDATE `+table+` SET state = ?, updated_at = `+nowSQL+` WHERE id = ?`, to, id)
	return err
}

// Close closes the database.
func (s *Store) Close() error { return s.DB.Close() }

// migrate applies embedded migrations in filename order, tracking them in
// the schema_migrations table. Each migration runs in its own transaction.
func (s *Store) migrate() error {
	if _, err := s.DB.Exec(`CREATE TABLE IF NOT EXISTS schema_migrations (
		version TEXT PRIMARY KEY,
		applied_at TEXT NOT NULL DEFAULT (` + nowSQL + `))`); err != nil {
		return fmt.Errorf("create schema_migrations: %w", err)
	}
	entries, err := fs.ReadDir(migrationFS, "migrations")
	if err != nil {
		return err
	}
	names := make([]string, 0, len(entries))
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), ".sql") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)

	// Pin one connection and turn foreign key enforcement off while migrations
	// run: rebuilding a table (the only way SQLite can change a CHECK) would
	// otherwise cascade-delete or null out rows in tables that reference it.
	// The pragma is a no-op inside a transaction, so it is set out here and
	// restored before the connection goes back to the pool.
	ctx := context.Background()
	conn, err := s.DB.Conn(ctx)
	if err != nil {
		return err
	}
	defer conn.Close()
	if _, err := conn.ExecContext(ctx, `PRAGMA foreign_keys = OFF`); err != nil {
		return err
	}
	defer conn.ExecContext(ctx, `PRAGMA foreign_keys = ON`)

	for _, name := range names {
		var n int
		if err := conn.QueryRowContext(ctx, `SELECT count(*) FROM schema_migrations WHERE version = ?`, name).Scan(&n); err != nil {
			return err
		}
		if n > 0 {
			continue
		}
		body, err := migrationFS.ReadFile("migrations/" + name)
		if err != nil {
			return err
		}
		tx, err := conn.BeginTx(ctx, nil)
		if err != nil {
			return err
		}
		if _, err := tx.Exec(string(body)); err != nil {
			tx.Rollback()
			return fmt.Errorf("migration %s: %w", name, err)
		}
		// Enforcement was off, so make sure the migration left no dangling references.
		if err := foreignKeyCheck(tx); err != nil {
			tx.Rollback()
			return fmt.Errorf("migration %s: %w", name, err)
		}
		if _, err := tx.Exec(`INSERT INTO schema_migrations(version) VALUES (?)`, name); err != nil {
			tx.Rollback()
			return err
		}
		if err := tx.Commit(); err != nil {
			return err
		}
	}
	return nil
}

// foreignKeyCheck fails if any row references a missing parent.
func foreignKeyCheck(tx *sql.Tx) error {
	rows, err := tx.Query(`PRAGMA foreign_key_check`)
	if err != nil {
		return err
	}
	defer rows.Close()
	if rows.Next() {
		return errors.New("foreign key check failed")
	}
	return rows.Err()
}
