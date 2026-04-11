# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A collection of standalone browser-based mini-apps. Each app is a single self-contained HTML file with inline CSS and JavaScript — no build tools, bundler, or package manager.

## Architecture

- **Single-file apps**: Each `.html` file is a complete app (markup + styles + logic). No external dependencies or shared assets.
- **`index.html`**: Tic Tac Toe game — two-player, tracks scores, highlights winning line.
- **`joke-generator.html`**: Fetches jokes from JokeAPI (`v2.jokeapi.dev`) with local fallback jokes, supports category filtering, copy/share.

## Development

Open any `.html` file directly in a browser — no server or build step required.

## Conventions

- Dark theme UI with shared color palette (`#1a1a2e`, `#16213e`, `#0f3460`, `#e94560`).
- Vanilla JS only — no frameworks or libraries.
- All styles are scoped within each file's `<style>` block.

## Repository

- **Remote**: GitHub at `vvidish/ClaudeCodeTest` (public)
- **Branch**: `main`

## Workflow

- **Always commit and push**: After completing any meaningful unit of work, commit changes to Git with a clear, descriptive commit message and push to GitHub. Never leave work uncommitted.
- **Commit frequently**: Prefer smaller, focused commits over large batches. Each commit should represent a logical change.
- **Push immediately**: Push to `origin/main` after every commit so no work is lost.
