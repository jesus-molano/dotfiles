--!nonstrict
-- AI Hub panel: switch default AI provider, launch Agent View / CLI / apps, inspect quotas.

local stateData = nil
local panelOpen = false

local PROVIDER_META = {
	antigravity = { glyph = "sparkles", color = "tertiary", label = "Antigravity" },
	claude = { glyph = "message-chatbot", color = "secondary", label = "Claude" },
	codex = { glyph = "brand-openai", color = "primary", label = "Codex" },
	t3code = { glyph = "terminal-2", color = "primary", label = "T3 Code" },
}

local function render()
	if not panelOpen then
		return
	end

	local activeId = type(stateData) == "table" and tostring(stateData.active or "claude") or "claude"
	local activeMeta = PROVIDER_META[activeId] or PROVIDER_META.claude

	local header = ui.row({ align = "center", justify = "space_between" }, {
		ui.row({ align = "center", gap = 10 }, {
			ui.row({ align = "center", justify = "center", width = 34, height = 34, fill = activeMeta.color .. "/0.16", radius = 10 }, {
				ui.glyph({ name = activeMeta.glyph, size = 18, color = activeMeta.color }),
			}),
			ui.column({ gap = 1 }, {
				ui.label({ text = "AI Hub", fontSize = 16, fontWeight = "bold", color = "on_surface" }),
				ui.label({ text = "Default: " .. activeMeta.label, fontSize = 11, color = "on_surface_variant" }),
			}),
		}),
		ui.row({ align = "center", gap = 2 }, {
			ui.button({ glyph = "refresh", variant = "ghost", tooltip = "Refresh", onClick = "onRefresh" }),
			ui.button({ glyph = "x", variant = "ghost", tooltip = "Close", onClick = "onCloseClicked" }),
		}),
	})

	local switcher = ui.column({ gap = 6 }, {
		ui.row({ gap = 6 }, {
			ui.button({
				text = "Antigravity",
				variant = activeId == "antigravity" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectAntigravity",
			}),
			ui.button({
				text = "Claude",
				variant = activeId == "claude" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectClaude",
			}),
		}),
		ui.row({ gap = 6 }, {
			ui.button({
				text = "Codex",
				variant = activeId == "codex" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectCodex",
			}),
			ui.button({
				text = "T3 Code",
				variant = activeId == "t3code" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectT3Code",
			}),
		}),
	})

	local actions = ui.row({ gap = 6 }, {
		ui.button({ text = "Open", glyph = "app-window", variant = "secondary", flexGrow = 1, onClick = "onOpenActive" }),
		ui.button({ text = "Agents", glyph = "layout-list", variant = "secondary", flexGrow = 1, tooltip = "Antigravity Agent View", onClick = "onOpenAgentView" }),
		ui.button({ text = "CLI", glyph = "terminal-2", variant = "secondary", flexGrow = 1, onClick = "onOpenCli" }),
		ui.button({ text = "/ai", glyph = "search", variant = "secondary", onClick = "onOpenLauncher" }),
	})

	local cards = {}
	local providers = type(stateData) == "table" and type(stateData.providers) == "table" and stateData.providers or {}
	if #providers == 0 then
		cards[#cards + 1] = ui.row({ fill = "on_surface/0.05", radius = 10, padding = 12, gap = 8, align = "center" }, {
			ui.glyph({ name = "loader-2", size = 16, color = "primary" }),
			ui.label({ text = "Loading AI provider status…", fontSize = 12, color = "on_surface_variant" }),
		})
	else
		for _, row in ipairs(providers) do
			local pid = type(row) == "table" and tostring(row.id or "") or ""
			if type(row) == "table" and (row.enabled == true or pid == activeId) then
				local meta = PROVIDER_META[pid] or { glyph = "sparkles", color = "secondary", label = tostring(row.label or pid) }
				local statusText = "Disabled in CodexBar"
				local cardChildren = {}

				if row.enabled == true then
					if row.error ~= nil and tostring(row.error) ~= "" then
						statusText = tostring(row.error)
					elseif tonumber(row.remaining) ~= nil then
						local win = (row.window ~= nil and tostring(row.window) ~= "") and (tostring(row.window) .. " · ") or ""
						local rst = (row.reset ~= nil and tostring(row.reset) ~= "") and ("Resets " .. tostring(row.reset)) or ""
						statusText = win .. string.format("%d%% left", math.floor(tonumber(row.remaining) + 0.5))
						if rst ~= "" then
							statusText = statusText .. " · " .. rst
						end
					else
						statusText = "Enabled"
					end
				end

				cardChildren[#cardChildren + 1] = ui.row({ align = "center", justify = "space_between" }, {
					ui.row({ align = "center", gap = 7 }, {
						ui.glyph({ name = meta.glyph, size = 14, color = meta.color }),
						ui.label({ text = meta.label, fontSize = 13, fontWeight = "semibold", color = "on_surface" }),
					}),
					ui.label({
						text = pid == activeId and "ACTIVE" or "",
						fontSize = 10,
						fontWeight = "bold",
						color = meta.color,
					}),
				})

				if tonumber(row.remaining) ~= nil then
					cardChildren[#cardChildren + 1] = ui.progress({
						progress = math.max(0, math.min(1, tonumber(row.remaining) / 100)),
						fill = meta.color,
						track = "on_surface/0.14",
						radius = 6,
						height = 6,
					})
				end

				cardChildren[#cardChildren + 1] = ui.label({
					text = statusText,
					fontSize = 11,
					color = (row.error ~= nil and tostring(row.error) ~= "") and "error" or "on_surface_variant",
					maxLines = 2,
				})

				cards[#cards + 1] = ui.column({
					key = "ai-card-" .. pid,
					fill = "surface_variant/0.58",
					radius = 12,
					padding = 10,
					gap = 6,
				}, cardChildren)
			end
		end
	end

	panel.render(ui.column({ flexGrow = 1, padding = 14, gap = 10 }, {
		header,
		ui.separator({ spacing = 2, color = "outline", opacity = 0.2 }),
		switcher,
		actions,
		ui.scroll({ key = "ai-hub-providers", flexGrow = 1, gap = 8 }, cards),
	}))
end

local function switchProvider(id)
	noctalia.runAsync("ai-provider set " .. id, function(result)
		if result ~= nil and result.exitCode == 0 then
			if type(stateData) ~= "table" then
				stateData = { active = id, providers = {} }
			else
				stateData.active = id
			end
			noctalia.state.set("ai_hub.data", stateData)
			noctalia.state.set("ai_hub.command", { action = "refresh", quick = false, activeOverride = id, ts = os.time() })
			render()
		end
	end, 5000)
end

noctalia.state.watch("ai_hub.data", function(value)
	if type(value) == "table" then
		stateData = value
		render()
	end
end)

function onOpen(_context)
	panelOpen = true
	local existing = noctalia.state.get("ai_hub.data")
	if type(existing) == "table" then
		stateData = existing
	end
	render()
	noctalia.state.set("ai_hub.command", { action = "refresh", quick = false, ts = os.time() })
end

function onClose()
	panelOpen = false
end

function onCloseClicked()
	panel.close()
end

function onRefresh()
	noctalia.state.set("ai_hub.command", { action = "refresh", quick = false, ts = os.time() })
end

function onSelectAntigravity()
	switchProvider("antigravity")
end

function onSelectClaude()
	switchProvider("claude")
end

function onSelectCodex()
	switchProvider("codex")
end

function onSelectT3Code()
	switchProvider("t3code")
end

function onOpenActive()
	noctalia.runAsync("hypr-ai --focus", function() end, 10000)
	panel.close()
end

function onOpenAgentView()
	noctalia.runAsync(
		"command -v agy >/dev/null 2>&1 && exec uwsm app -t service -- ghostty -e agy agentview || exec notify-send 'AI Hub' 'Antigravity CLI (agy) is not installed.'",
		function() end,
		5000
	)
	panel.close()
end

function onOpenCli()
	noctalia.runAsync("hypr-ai --cli", function() end, 5000)
	panel.close()
end

function onOpenLauncher()
	panel.close()
	noctalia.runAsync("noctalia msg panel-open launcher /ai", function() end, 5000)
end
