-- Runs only when the Postgres volume is first created.
-- Gives the test suite its own database so it can never touch development data.
CREATE DATABASE pulsewatch_test OWNER pulsewatch;
