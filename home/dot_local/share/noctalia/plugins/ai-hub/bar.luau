--!nonstrict
-- AI Hub bar widget: shows active AI provider, compact quota gauge, and quick actions.

local refreshIntervalSec = tonumber(noctalia.getConfig("refreshIntervalSec")) or 180
local stateData = nil
local requestInFlight = false
local inFlightQuick = false
local requestGeneration = 0
local pendingRefresh = false
local pendingQuick = false

local PROVIDER_META = {
	antigravity = { glyph = "sparkles", color = "tertiary", label = "Antigravity", short = "AGY" },
	claude = { glyph = "message-chatbot", color = "secondary", label = "Claude", short = "CLD" },
	codex = { glyph = "brand-openai", color = "primary", label = "Codex", short = "CDX" },
	t3code = { glyph = "terminal-2", color = "primary", label = "T3 Code", short = "T3" },
	grokbot = { glyph = "robot", color = "tertiary", label = "Grok Bot", short = "GRK" },
}

local function activeRow()
	if type(stateData) ~= "table" or type(stateData.providers) ~= "table" then
		return nil
	end
	for _, row in ipairs(stateData.providers) do
		if type(row) == "table" and row.id == stateData.active then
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

local function formatWindowsSummary(windows, compactBar)
	if #windows == 0 then
		return nil
	end
	local limit = math.min(#windows, 2)
	local omitLabels = false
	if compactBar == true and limit >= 2 then
		for i = 1, limit do
			if #windows[i].window > 4 then
				omitLabels = true
				break
			end
		end
	end
	local parts = {}
	for i = 1, limit do
		local win = windows[i]
		local pct = string.format("%d%%", math.floor(win.remaining + 0.5))
		if omitLabels or win.window == "" then
			parts[#parts + 1] = pct
		else
			parts[#parts + 1] = win.window .. " " .. pct
		end
	end
	return table.concat(parts, " · ")
end

local function render()
	local activeId = type(stateData) == "table" and tostring(stateData.active or "claude") or "claude"
	local meta = PROVIDER_META[activeId] or PROVIDER_META.claude
	local current = activeRow()
	local windows = getRowWindows(current)
	local summary = formatWindowsSummary(windows, true)

	local vertical = barWidget.isVertical()

	if vertical then
		local children = {
			ui.glyph({ name = meta.glyph, size = 14, color = meta.color }),
		}
		if #windows == 1 then
			local remaining = windows[1].remaining
			children[#children + 1] = ui.label({
				text = string.format("%d%%", math.floor(remaining + 0.5)),
				fontSize = 10,
				fontWeight = "semibold",
				color = "on_surface",
				maxLines = 1,
			})
			children[#children + 1] = ui.progress({
				progress = math.max(0, math.min(1, remaining / 100)),
				fill = meta.color,
				track = "on_surface/0.16",
				radius = 2,
				width = 22,
				height = 3,
			})
		elseif #windows >= 2 then
			for i = 1, 2 do
				local remaining = windows[i].remaining
				children[#children + 1] = ui.label({
					text = string.format("%d%%", math.floor(remaining + 0.5)),
					fontSize = 9,
					fontWeight = "semibold",
					color = "on_surface",
					maxLines = 1,
				})
				children[#children + 1] = ui.progress({
					progress = math.max(0, math.min(1, remaining / 100)),
					fill = meta.color,
					track = "on_surface/0.16",
					radius = 2,
					width = 22,
					height = 2,
				})
			end
		else
			children[#children + 1] = ui.label({
				text = meta.short,
				fontSize = 9,
				fontWeight = "bold",
				color = "on_surface",
				maxLines = 1,
			})
		end
		barWidget.render(ui.column({ gap = 2, align = "center" }, children))
	else
		local children = {
			ui.glyph({ name = meta.glyph, size = 13, color = meta.color }),
			ui.label({ text = meta.short, fontSize = 11, fontWeight = "bold", color = "on_surface", maxLines = 1 }),
		}

		if #windows == 1 then
			local remaining = windows[1].remaining
			children[#children + 1] = ui.progress({
				progress = math.max(0, math.min(1, remaining / 100)),
				fill = meta.color,
				track = "on_surface/0.16",
				radius = 6,
				width = 24,
				height = 5,
			})
			children[#children + 1] = ui.label({
				text = summary,
				fontSize = 11,
				fontWeight = "semibold",
				color = "on_surface",
				maxLines = 1,
			})
		elseif #windows >= 2 then
			local bars = {}
			for i = 1, 2 do
				bars[#bars + 1] = ui.progress({
					progress = math.max(0, math.min(1, windows[i].remaining / 100)),
					fill = meta.color,
					track = "on_surface/0.16",
					radius = 2,
					width = 22,
					height = 2,
				})
			end
			children[#children + 1] = ui.column({ gap = 2, align = "center" }, bars)
			children[#children + 1] = ui.label({
				text = summary,
				fontSize = 10,
				fontWeight = "semibold",
				color = "on_surface",
				maxLines = 1,
			})
		end

		barWidget.render(ui.row({ gap = 5, align = "center" }, children))
	end

	local tooltip = {
		{ key = "Active AI", value = meta.label },
	}
	if type(stateData) == "table" and type(stateData.providers) == "table" then
		for _, row in ipairs(stateData.providers) do
			if type(row) == "table" then
				local rowMeta = PROVIDER_META[tostring(row.id or "")] or { label = tostring(row.label or "AI") }
				local val = "Disabled"
				if row.enabled == true then
					local rowWindows = getRowWindows(row)
					local rowSummary = formatWindowsSummary(rowWindows)
					if row.error ~= nil and tostring(row.error) ~= "" then
						val = "Error: " .. tostring(row.error)
					elseif rowSummary ~= nil then
						val = rowSummary .. " left"
					else
						val = "Ready"
					end
				end
				tooltip[#tooltip + 1] = { key = rowMeta.label, value = val }
			end
		end
	end
	barWidget.setTooltip(tooltip)
end

local function setRefreshing(flag)
	noctalia.state.set("ai_hub.refreshing", flag == true)
end

local function queueRefresh(quick)
	local isQuick = quick == true
	if pendingRefresh then
		-- Never downgrade a pending full refresh to a quick metadata-only fetch.
		pendingQuick = pendingQuick and isQuick
	else
		pendingRefresh = true
		pendingQuick = isQuick
	end
end

local function applyRefreshError(errMsg)
	if type(stateData) == "table" and type(stateData.providers) == "table" and #stateData.providers > 0 then
		local changed = false
		for _, row in ipairs(stateData.providers) do
			if
				type(row) == "table"
				and row.enabled == true
				and #getRowWindows(row) == 0
				and (row.error == nil or tostring(row.error) == "")
			then
				row.error = errMsg
				changed = true
			end
		end
		if changed then
			noctalia.state.set("ai_hub.data", stateData)
			render()
		end
	else
		stateData = {
			active = (type(stateData) == "table" and stateData.active) or "claude",
			providers = {},
			refreshError = errMsg,
		}
		noctalia.state.set("ai_hub.data", stateData)
		render()
	end
end

local function refresh(quick)
	local isQuick = quick == true
	if requestInFlight then
		-- Coalesce onto an already-running full refresh; only queue to upgrade a quick one.
		if inFlightQuick and not isQuick then
			queueRefresh(false)
		end
		return
	end
	requestInFlight = true
	inFlightQuick = isQuick
	pendingRefresh = false
	pendingQuick = false
	requestGeneration = requestGeneration + 1
	local myGeneration = requestGeneration
	setRefreshing(not isQuick)
	-- Exceed ai-hub-status's 25s per-provider timeout so partial JSON still returns.
	local cmd = isQuick and "ai-hub-status --no-quota" or "timeout 30s ai-hub-status"
	local started = noctalia.runAsync(cmd, function(result)
		requestInFlight = false
		inFlightQuick = false
		local applied = false
		if myGeneration == requestGeneration and result ~= nil and result.exitCode == 0 then
			local decoded = noctalia.json.decode(result.stdout or "")
			if type(decoded) == "table" and decoded.active ~= nil then
				stateData = decoded
				noctalia.state.set("ai_hub.data", decoded)
				render()
				applied = true
			end
		end
		if not applied and not isQuick and myGeneration == requestGeneration then
			local errMsg = (result ~= nil and result.exitCode == 124) and "Status refresh timed out" or "Status refresh failed"
			applyRefreshError(errMsg)
		end
		if pendingRefresh then
			local nextQuick = pendingQuick
			pendingRefresh = false
			pendingQuick = false
			refresh(nextQuick)
		else
			setRefreshing(false)
		end
	end, 32000)
	-- Noctalia returns false without calling the callback when its concurrent command cap is hit.
	if started == false then
		requestInFlight = false
		inFlightQuick = false
		pendingRefresh = false
		pendingQuick = false
		if not isQuick and myGeneration == requestGeneration then
			applyRefreshError("Status refresh failed")
		end
		setRefreshing(false)
	end
end

noctalia.state.watch("ai_hub.command", function(value)
	if type(value) == "table" and value.action == "refresh" then
		local isQuick = value.quick == true
		local invalidate = value.invalidate == true or value.activeOverride ~= nil
		local force = value.force == true
		if value.activeOverride ~= nil then
			if type(stateData) ~= "table" then
				stateData = { active = value.activeOverride, providers = {} }
			else
				stateData.active = value.activeOverride
			end
			render()
		end
		if requestInFlight then
			-- Invalidate only after mutations so an in-flight pre-change snapshot is discarded.
			if invalidate then
				requestGeneration = requestGeneration + 1
				queueRefresh(isQuick)
			elseif force or (inFlightQuick and not isQuick) then
				-- Let the in-flight refresh apply first, then run one follow-up fetch.
				queueRefresh(isQuick)
			end
		else
			refresh(isQuick)
		end
	end
end)

noctalia.state.watch("ai_hub.data", function(value)
	if type(value) == "table" then
		stateData = value
		render()
	end
end)

function onConfigChanged()
	render()
end

function update()
	refreshIntervalSec = tonumber(noctalia.getConfig("refreshIntervalSec")) or 180
	noctalia.setUpdateInterval(refreshIntervalSec * 1000)
	render()
	refresh(false)
end

function onClick()
	noctalia.togglePanel("noctalia/ai-hub:panel")
end

function onRightClick()
	noctalia.runAsync("hypr-ai", function() end, 10000)
end

local existing = noctalia.state.get("ai_hub.data")
if type(existing) == "table" then
	stateData = existing
end

setRefreshing(false)
noctalia.setUpdateInterval(refreshIntervalSec * 1000)
render()
refresh(false)
