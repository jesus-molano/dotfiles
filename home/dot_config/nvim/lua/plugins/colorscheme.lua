local function read_active_palette()
  local fallback = {
    primary = "#ff5b4d",
    secondary = "#83a7c4",
    tertiary = "#c4a663",
    error = "#d86f91",
    surface = "#14171c",
    surface_variant = "#1b1f26",
    outline = "#454b57",
    foreground = "#f1f3f5",
    muted = "#a8afba",
    background = "#090a0d",
    green = "#73bd8a",
    yellow = "#d8aa5d",
    magenta = "#b98eaa",
    cyan = "#7fa4c0",
  }

  local active_palette = vim.fn.expand("~/.config/noctalia/generated/active-palette.json")
  local fallback_palette = vim.fn.expand("~/.config/noctalia/palettes/ProjectAtlas.json")
  local palette_path = vim.uv.fs_stat(active_palette) and active_palette or fallback_palette
  local ok_read, lines = pcall(vim.fn.readfile, palette_path)
  if ok_read then
    local ok_decode, palette = pcall(vim.json.decode, table.concat(lines, "\n"))
    local dark = ok_decode and palette and palette.dark
    local terminal = dark and dark.terminal
    if dark and terminal then
      fallback.primary = dark.mPrimary or fallback.primary
      fallback.secondary = dark.mSecondary or fallback.secondary
      fallback.tertiary = dark.mTertiary or fallback.tertiary
      fallback.error = dark.mError or fallback.error
      fallback.surface = dark.mSurface or fallback.surface
      fallback.surface_variant = dark.mSurfaceVariant or fallback.surface_variant
      fallback.outline = dark.mOutline or fallback.outline
      fallback.foreground = terminal.foreground or fallback.foreground
      fallback.muted = dark.mOnSurfaceVariant or fallback.muted
      fallback.background = terminal.background or fallback.background
      fallback.green = terminal.normal and terminal.normal.green or fallback.green
      fallback.yellow = terminal.normal and terminal.normal.yellow or fallback.yellow
      fallback.magenta = terminal.normal and terminal.normal.magenta or fallback.magenta
      fallback.cyan = terminal.normal and terminal.normal.cyan or fallback.cyan
    end
  end

  return fallback
end

local function relative_luminance(hex)
  if type(hex) ~= "string" or not hex:match("^#%x%x%x%x%x%x$") then
    return 0
  end
  local function channel(offset)
    local value = tonumber(hex:sub(offset, offset + 1), 16) / 255
    if value <= 0.04045 then
      return value / 12.92
    end
    return ((value + 0.055) / 1.055) ^ 2.4
  end
  return 0.2126 * channel(2) + 0.7152 * channel(4) + 0.0722 * channel(6)
end

local active_colors = read_active_palette()
local is_light = relative_luminance(active_colors.surface) > 0.5
local active_flavour = is_light and "latte" or "mocha"
local overrides = {
  rosewater = active_colors.tertiary,
  flamingo = active_colors.error,
  pink = active_colors.magenta,
  mauve = active_colors.magenta,
  red = active_colors.error,
  maroon = active_colors.error,
  peach = active_colors.primary,
  yellow = active_colors.yellow,
  green = active_colors.green,
  teal = active_colors.cyan,
  sky = active_colors.cyan,
  sapphire = active_colors.secondary,
  blue = active_colors.secondary,
  lavender = active_colors.primary,
  text = active_colors.foreground,
  subtext1 = active_colors.muted,
  subtext0 = active_colors.muted,
  overlay2 = active_colors.muted,
  overlay1 = active_colors.outline,
  overlay0 = active_colors.outline,
  surface2 = active_colors.outline,
  surface1 = active_colors.surface_variant,
  surface0 = active_colors.surface,
  base = active_colors.background,
  mantle = active_colors.background,
  crust = active_colors.background,
}

return {
  {
    "LazyVim/LazyVim",
    opts = { colorscheme = is_light and "catppuccin-latte" or "catppuccin-mocha" },
  },
  {
    "catppuccin/nvim",
    name = "catppuccin",
    lazy = true,
    opts = {
      flavour = active_flavour,
      color_overrides = {
        mocha = overrides,
        latte = overrides,
      },
      default_integrations = true,
      integrations = {
        aerial = true,
        blink_cmp = true,
        dap = true,
        dap_ui = true,
        flash = true,
        gitsigns = true,
        mason = true,
        neotree = true,
        native_lsp = { enabled = true },
        noice = true,
        mini = { enabled = true },
        snacks = true,
        treesitter = true,
        treesitter_context = true,
        which_key = true,
      },
    },
  },
}
