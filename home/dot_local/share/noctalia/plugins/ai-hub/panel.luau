--!nonstrict
-- AI Hub panel: switch default AI provider, launch Agent View / CLI / apps, inspect quotas.

local stateData = nil
local panelOpen = false
local isRefreshing = false
local commandSeq = 0
local pendingToggles = {}

local TOGGLE_HANDLERS = {
	antigravity = "onToggleAntigravity",
	claude = "onToggleClaude",
	codex = "onToggleCodex",
}

local PROVIDER_META = {
	antigravity = { glyph = "sparkles", color = "tertiary", label = "Antigravity" },
	claude = { glyph = "message-chatbot", color = "secondary", label = "Claude" },
	codex = { glyph = "brand-openai", color = "primary", label = "Codex" },
	t3code = { glyph = "terminal-2", color = "primary", label = "T3 Code" },
	grokbot = { glyph = "robot", color = "tertiary", label = "Grok Bot" },
}

local function findProviderRow(id)
	if type(stateData) ~= "table" or type(stateData.providers) ~= "table" then
		return nil
	end
	for _, row in ipairs(stateData.providers) do
		if type(row) == "table" and row.id == id then
			return row
		end
	end
	return nil
end

local function getRowWindows(row)
	if type(row) ~= "table" then
		return {}
	end
	local windows = {}
	if type(row.windows) == "table" and #row.windows > 0 then
		for _, item in ipairs(row.windows) do
			if type(item) == "table" and tonumber(item.remaining) ~= nil then
				windows[#windows + 1] = {
					window = tostring(item.window or ""),
					remaining = tonumber(item.remaining),
					reset = tostring(item.reset or ""),
				}
			end
		end
	end
	if #windows == 0 and tonumber(row.remaining) ~= nil then
		windows[1] = {
			window = tostring(row.window or ""),
			remaining = tonumber(row.remaining),
			reset = tostring(row.reset or ""),
		}
	end
	return windows
end

local function renderWindowMeter(win, color)
	local pct = math.floor(win.remaining + 0.5)
	local leftParts = {}
	if win.window ~= "" then
		leftParts[#leftParts + 1] = ui.label({
			text = win.window,
			fontSize = 11,
			fontWeight = "bold",
			color = "on_surface",
			maxLines = 1,
		})
	end
	leftParts[#leftParts + 1] = ui.label({
		text = string.format("%d%% left", pct),
		fontSize = 11,
		fontWeight = "semibold",
		color = "on_surface_variant",
		maxLines = 1,
	})
	local headerChildren = {
		ui.row({ align = "center", gap = 6 }, leftParts),
	}
	if win.reset ~= "" then
		headerChildren[#headerChildren + 1] = ui.label({
			text = "Resets " .. win.reset,
			fontSize = 10,
			color = "on_surface_variant",
			maxWidth = 210,
			textAlign = "end",
			maxLines = 1,
		})
	end
	return ui.column({ gap = 3 }, {
		ui.row({ align = "center", justify = "space_between", gap = 8 }, headerChildren),
		ui.progress({
			progress = math.max(0, math.min(1, win.remaining / 100)),
			fill = color,
			track = "on_surface/0.14",
			radius = 4,
			height = 5,
		}),
	})
end

local function requestRefresh(quick, activeOverride, invalidate, force)
	-- Include a monotonic seq so rapid commands within the same second are not deduplicated.
	commandSeq = commandSeq + 1
	local payload = {
		action = "refresh",
		quick = quick == true,
		seq = commandSeq,
		ts = os.time(),
	}
	if activeOverride ~= nil then
		payload.activeOverride = activeOverride
	end
	if invalidate == true then
		payload.invalidate = true
	end
	if force == true then
		payload.force = true
	end
	noctalia.state.set("ai_hub.command", payload)
end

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
			ui.button({
				glyph = isRefreshing and "loader-2" or "refresh",
				variant = "ghost",
				tooltip = isRefreshing and "Refreshing…" or "Refresh",
				onClick = "onRefresh",
			}),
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
			ui.button({
				text = "Codex",
				variant = activeId == "codex" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectCodex",
			}),
		}),
		ui.row({ gap = 6 }, {
			ui.button({
				text = "T3 Code",
				variant = activeId == "t3code" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectT3Code",
			}),
			ui.button({
				text = "Grok Bot",
				variant = activeId == "grokbot" and "primary" or "secondary",
				flexGrow = 1,
				onClick = "onSelectGrokBot",
			}),
		}),
	})

	local actions = ui.row({ gap = 6 }, {
		ui.button({ text = "Open", glyph = "app-window", variant = "secondary", flexGrow = 1, onClick = "onOpenActive" }),
		ui.button({ text = "Agents", glyph = "layout-list", variant = "secondary", flexGrow = 1, tooltip = "Antigravity Agent View", onClick = "onOpenAgentView" }),
		ui.button({
			text = "CLI",
			glyph = "terminal-2",
			variant = "secondary",
			flexGrow = 1,
			enabled = activeId ~= "grokbot",
			tooltip = activeId == "grokbot" and "Grok Bot has no CLI" or "Open active AI CLI",
			onClick = "onOpenCli",
		}),
		ui.button({ text = "/ai", glyph = "search", variant = "secondary", onClick = "onOpenLauncher" }),
	})

	local cards = {}
	local providers = type(stateData) == "table" and type(stateData.providers) == "table" and stateData.providers or {}
	if #providers == 0 then
		local refreshError = type(stateData) == "table"
			and type(stateData.refreshError) == "string"
			and stateData.refreshError ~= ""
			and stateData.refreshError
			or nil
		if refreshError ~= nil and not isRefreshing then
			cards[#cards + 1] = ui.row({ fill = "on_surface/0.05", radius = 10, padding = 12, gap = 8, align = "center" }, {
				ui.glyph({ name = "alert-circle", size = 16, color = "error" }),
				ui.label({ text = refreshError, fontSize = 12, color = "error", maxLines = 2 }),
			})
		else
			cards[#cards + 1] = ui.row({ fill = "on_surface/0.05", radius = 10, padding = 12, gap = 8, align = "center" }, {
				ui.glyph({ name = "loader-2", size = 16, color = "primary" }),
				ui.label({ text = "Loading AI provider status…", fontSize = 12, color = "on_surface_variant" }),
			})
		end
	else
		for _, row in ipairs(providers) do
			local pid = type(row) == "table" and tostring(row.id or "") or ""
			if type(row) == "table" and pid ~= "" then
				local meta = PROVIDER_META[pid] or { glyph = "sparkles", color = "secondary", label = tostring(row.label or pid) }
				local isEnabled = row.enabled == true
				local isPending = pendingToggles[pid] == true
				local rowWindows = getRowWindows(row)
				local hasError = row.error ~= nil and tostring(row.error) ~= ""
				local cardChildren = {}

				local rightControls = {}
				if pid == activeId then
					rightControls[#rightControls + 1] = ui.label({
						text = "DEFAULT",
						fontSize = 10,
						fontWeight = "bold",
						color = meta.color,
					})
				end
				if TOGGLE_HANDLERS[pid] ~= nil then
					if isEnabled then
						rightControls[#rightControls + 1] = ui.button({
							glyph = "eye-off",
							variant = "ghost",
							controlSize = "sm",
							tooltip = "Disable " .. meta.label .. " in CodexBar",
							enabled = not isPending,
							onClick = TOGGLE_HANDLERS[pid],
						})
					else
						rightControls[#rightControls + 1] = ui.button({
							text = "Enable",
							variant = "secondary",
							controlSize = "sm",
							tooltip = "Enable " .. meta.label .. " in CodexBar",
							enabled = not isPending,
							onClick = TOGGLE_HANDLERS[pid],
						})
					end
				end

				cardChildren[#cardChildren + 1] = ui.row({ align = "center", justify = "space_between" }, {
					ui.row({ align = "center", gap = 7 }, {
						ui.glyph({ name = meta.glyph, size = 14, color = isEnabled and meta.color or "on_surface_variant" }),
						ui.label({
							text = meta.label,
							fontSize = 13,
							fontWeight = "semibold",
							color = isEnabled and "on_surface" or "on_surface_variant",
						}),
					}),
					ui.row({ align = "center", gap = 6 }, rightControls),
				})

				if isPending then
					cardChildren[#cardChildren + 1] = ui.label({
						text = "Updating CodexBar…",
						fontSize = 11,
						color = "on_surface_variant",
						maxLines = 2,
					})
				elseif not isEnabled then
					cardChildren[#cardChildren + 1] = ui.label({
						text = "Disabled in CodexBar",
						fontSize = 11,
						color = "on_surface_variant",
						maxLines = 2,
					})
				elseif hasError then
					cardChildren[#cardChildren + 1] = ui.label({
						text = tostring(row.error),
						fontSize = 11,
						color = "error",
						maxLines = 2,
					})
				elseif #rowWindows > 0 then
					local meterNodes = {}
					for _, win in ipairs(rowWindows) do
						meterNodes[#meterNodes + 1] = renderWindowMeter(win, meta.color)
					end
					cardChildren[#cardChildren + 1] = ui.column({ gap = 6 }, meterNodes)
				elseif isRefreshing then
					cardChildren[#cardChildren + 1] = ui.label({
						text = "Refreshing…",
						fontSize = 11,
						color = "on_surface_variant",
						maxLines = 2,
					})
				else
					cardChildren[#cardChildren + 1] = ui.label({
						text = "Enabled",
						fontSize = 11,
						color = "on_surface_variant",
						maxLines = 2,
					})
				end

				cards[#cards + 1] = ui.column({
					key = "ai-card-" .. pid,
					fill = isEnabled and "surface_variant/0.58" or "on_surface/0.05",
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
			requestRefresh(false, id, true)
			render()
		end
	end, 5000)
end

-- CodexBar CLI has no Linux settings UI, so toggle provider enablement from the card.
local function toggleProvider(id)
	if TOGGLE_HANDLERS[id] == nil or pendingToggles[id] then
		return
	end
	local row = findProviderRow(id)
	local nextEnabled = not (row ~= nil and row.enabled == true)
	pendingToggles[id] = true
	render()
	local cmd = string.format("codexbar config %s --provider %s --json", nextEnabled and "enable" or "disable", id)
	noctalia.runAsync(cmd, function(result)
		pendingToggles[id] = nil
		if result ~= nil and result.exitCode == 0 then
			-- Re-fetch after the async CLI call in case stateData refreshed in the meantime.
			local currentRow = findProviderRow(id)
			if currentRow ~= nil then
				currentRow.enabled = nextEnabled
				currentRow.remaining = nil
				currentRow.window = ""
				currentRow.reset = ""
				currentRow.windows = {}
				currentRow.error = ""
				noctalia.state.set("ai_hub.data", stateData)
			end
			if nextEnabled then
				isRefreshing = true
			end
			requestRefresh(false, nil, true)
			render()
		else
			local meta = PROVIDER_META[id]
			local label = meta ~= nil and meta.label or id
			noctalia.notifyError("AI Hub", "Could not update " .. label .. " in CodexBar.")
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

noctalia.state.watch("ai_hub.refreshing", function(value)
	local nextRefreshing = value == true
	if isRefreshing ~= nextRefreshing then
		isRefreshing = nextRefreshing
		render()
	end
end)

function onOpen(_context)
	panelOpen = true
	local existing = noctalia.state.get("ai_hub.data")
	if type(existing) == "table" then
		stateData = existing
	end
	isRefreshing = noctalia.state.get("ai_hub.refreshing") == true
	render()
	requestRefresh(false)
end

function onClose()
	panelOpen = false
end

function onCloseClicked()
	panel.close()
end

function onRefresh()
	requestRefresh(false, nil, false, true)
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

function onSelectGrokBot()
	switchProvider("grokbot")
end

function onToggleAntigravity()
	toggleProvider("antigravity")
end

function onToggleClaude()
	toggleProvider("claude")
end

function onToggleCodex()
	toggleProvider("codex")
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
