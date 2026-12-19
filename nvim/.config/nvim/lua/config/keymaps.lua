local map = vim.keymap.set

-- Copiar utilidades
map("n", "<leader>yy", "<cmd>%y+<cr>", { desc = "Copy entire file" })
map("n", "<leader>ya", '<cmd>let @+ = expand("%:p")<cr>', { desc = "Copy absolute path" })
map("n", "<leader>yr", '<cmd>let @+ = expand("%:.")<cr>', { desc = "Copy relative path" })

-- CLI agents stay outside Neovim. These mappings copy precise editor context
-- and focus the active AI window through hypr-ai.
map("n", "<leader>ao", function()
  require("config.ai_context").copy_context_and_focus()
end, { desc = "Copy context and focus active AI" })
map("x", "<leader>ao", function()
  require("config.ai_context").copy_selection_and_focus()
end, { desc = "Copy selection and focus active AI" })
