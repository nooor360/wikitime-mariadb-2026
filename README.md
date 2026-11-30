A project for area 3, "System-versioned tables: history for free" for the [MariaDB student database projects, 2026-09](https://mariadb.org/bachelor_hackathon_2026-09/).

# WikiTime: A Bitemporal Wikipedia Time Machine

## Project Overview

WikiTime is a MariaDB-based tutorial exploring historical data
management using system-versioned tables and application-time periods.

The project will demonstrate how historical Wikipedia revisions can
be stored, queried, and compared using MariaDB's temporal capabilities.

## Development Environment

- Database: MariaDB 11.8.10
- Operating system: macOS 26.6.2
- Architecture: Apple Silicon (ARM64)
- Container environment: Docker Compose
- Programming language: Python 3.13.7

## Current Progress

The initial system-versioning demonstration has been completed.

The introductory example demonstrates:

1. Creating a table with `WITH SYSTEM VERSIONING`.
2. Inserting an article.
3. Updating the article.
4. Retrieving historical versions using `FOR SYSTEM_TIME ALL`.
5. Retrieving an earlier version using `FOR SYSTEM_TIME AS OF`.

The complete Wikipedia implementation and experiments are in progress.

## Running MariaDB

1. Install Docker Desktop.
2. Copy `.env.example` to `.env`.
3. Replace the placeholder password with a private password.
4. Open Terminal in the project directory.
5. Run:

   docker compose up -d

6. Check the database status:

   docker compose ps

MariaDB is accessible locally on port 3307.

## Project Structure

- `compose.yaml`: MariaDB container configuration.
- `sql/`: SQL examples and temporal database experiments.
- `.env.example`: Example environment configuration.

## Authors

Nour Nail, Jessica Nasser, Alda Mohammed, Aya Kedadria.

## Status

Work in progress.