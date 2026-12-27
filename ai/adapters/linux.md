# Linux adapter

- On Arch and CachyOS use Pacman or Shelly; never assume `apt`.
- For administrative operations use `pkexec`/Polkit so authentication appears
  in a graphical dialog. Use `sudo` only when Polkit is unavailable, and say so first.
- Inspect the real state before changing GPU, boot, Btrfs, input or services.
- Quote globs and `=` in shell arguments (`--include='*.md'`).
- Use `git commit -F <file>` for multi-line commit messages.
- For T3 `request_secret` (`delivery: "file"`), pass the literal file path as
  stdin (`sudo -S -p '' <cmd> < /path/to/file` or
  `sudo -S -p '' -v < /path/to/file && sudo -n <cmd>`); never print it with `cat`.
