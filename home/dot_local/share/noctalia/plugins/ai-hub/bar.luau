--!nonstrict
-- AI Hub bar widget: shows active AI provider, compact quota gauge, and quick actions.

local refreshIntervalSec = tonumber(noctalia.getConfig("refreshIntervalSec")) or 180
local stateData = nil
local requestInFlight = false
local requestGeneration = 0
local pendingRefresh = false
local pendingQuick = false

local PROVIDER_META = {
	antigravity = { glyph = "sparkles", color = "tertiary", label = "Antigravity", short = "AGY" },
	claude = { glyph = "message-chatbot", color = "secondary", label = "Claude", short = "CLD" },
	codex = { glyph = "brand-openai", color = "primary", label = "Codex", short = "CDX" },
	t3code = { glyph = "terminal-2", color = "primary", label = "T3 Code", short = "T3" },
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

local function render()
	local activeId = type(stateData) == "table" and tostring(stateData.active or "claude") or "claude"
	local meta = PROVIDER_META[activeId] or PROVIDER_META.claude
	local current = activeRow()
	local remaining = current ~= nil and tonumber(current.remaining) or nil

	local vertical = barWidget.isVertical()

	if vertical then
		local children = {
			ui.glyph({ name = meta.glyph, size = 14, color = meta.color }),
		}
		if remaining ~= nil then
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

		if remaining ~= nil then
			children[#children + 1] = ui.progress({
				progress = math.max(0, math.min(1, remaining / 100)),
				fill = meta.color,
				track = "on_surface/0.16",
				radius = 6,
				width = 24,
				height = 5,
			})
			children[#children + 1] = ui.label({
				text = string.format("%d%%", math.floor(remaining + 0.5)),
				fontSize = 11,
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
					if row.error ~= nil and tostring(row.error) ~= "" then
						val = "Error: " .. tostring(row.error)
					elseif tonumber(row.remaining) ~= nil then
						local win = (row.window ~= nil and tostring(row.window) ~= "") and (tostring(row.window) .. " ") or ""
						val = win .. string.format("%d%% left", math.floor(tonumber(row.remaining) + 0.5))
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

local function refresh(quick)
	if requestInFlight then
		pendingRefresh = true
		pendingQuick = pendingQuick and quick
		return
	end
	requestInFlight = true
	pendingRefresh = false
	requestGeneration = requestGeneration + 1
	local myGeneration = requestGeneration
	-- Exceed ai-hub-status's 25s per-provider timeout so partial JSON still returns.
	local cmd = quick and "ai-hub-status --no-quota" or "timeout 30s ai-hub-status"
	noctalia.runAsync(cmd, function(result)
		requestInFlight = false
		if myGeneration == requestGeneration and result ~= nil and result.exitCode == 0 then
			local decoded = noctalia.json.decode(result.stdout or "")
			if type(decoded) == "table" and decoded.active ~= nil then
				stateData = decoded
				noctalia.state.set("ai_hub.data", decoded)
				render()
			end
		end
		if pendingRefresh then
			local nextQuick = pendingQuick
			pendingRefresh = false
			pendingQuick = false
			refresh(nextQuick)
		end
	end, 32000)
end

noctalia.state.watch("ai_hub.command", function(value)
	if type(value) == "table" and value.action == "refresh" then
		requestGeneration = requestGeneration + 1
		if value.activeOverride ~= nil then
			if type(stateData) ~= "table" then
				stateData = { active = value.activeOverride, providers = {} }
			else
				stateData.active = value.activeOverride
			end
			render()
		end
		if requestInFlight then
			pendingRefresh = true
			pendingQuick = value.quick == true
		else
			refresh(value.quick == true)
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

noctalia.setUpdateInterval(refreshIntervalSec * 1000)
render()
refresh(false)
