extends CenterContainer

# 此场景只收发 JSON。计算与存档格式由本机 Python 接口负责。
const URL := "http://127.0.0.1:8765/v1/step"
const LABELS := {
	"joy": "喜悦", "anger": "愤怒", "sadness": "悲伤", "fear": "害怕",
	"surprise": "惊讶", "longing": "思念", "guilt": "愧疚", "neutral": "平静",
	"disgust": "厌恶", "trust": "信任", "love": "依恋",
	"approach": "靠近", "withdraw": "退避", "still": "停留",
	"regulated": "稳定", "hyper": "高唤醒", "hypo": "低唤醒",
}
const EVENTS := {"gift": "送礼", "betrayal": "背叛", "idle": "休息 1 小时"}
var snapshot := ""
var current_event := ""
var previous: Dictionary = {}
var smoke := OS.get_cmdline_user_args().has("--smoke")


func _ready() -> void:
	$HTTP.request_completed.connect(_on_response)
	$Layout/Controls/Gift.pressed.connect(_step.bind("gift"))
	$Layout/Controls/Betrayal.pressed.connect(_step.bind("betrayal"))
	$Layout/Controls/Idle.pressed.connect(_step.bind("idle"))
	$Layout/Controls/Reset.pressed.connect(get_tree().reload_current_scene)
	if smoke:
		_step("gift")


func _step(event: String) -> void:
	current_event = event
	var payload := {"event": event, "elapsed_seconds": 3600 if event == "idle" else 60}
	if not snapshot.is_empty():
		payload["snapshot"] = snapshot
	else:
		# 个性只在首次创建时传入，后续由快照延续。
		payload["personality"] = {"extraversion": 0.15, "neuroticism": 0.75}
	_set_busy(true)
	%Status.text = "正在请求本机接口…"
	var err: int = $HTTP.request(URL, ["Content-Type: application/json"],
			HTTPClient.METHOD_POST, JSON.stringify(payload))
	if err != OK:
		_fail(error_string(err))


func _on_response(result: int, code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_set_busy(false)
	if result != HTTPRequest.RESULT_SUCCESS:
		_fail("连接失败。请启动 python game_server.py 或双击 Start-Emotion.cmd 后重试。")
		return
	var data = JSON.parse_string(body.get_string_from_utf8())
	if not data is Dictionary:
		_fail("接口未返回 JSON 对象。")
		return
	if code != 200:
		_fail("HTTP %s  %s" % [code, data.get("error", "请求失败")])
		return
	if not data.has_all(["dominant", "action", "zone", "snapshot", "raw"]) \
			or not data.snapshot is String or data.snapshot.is_empty() \
			or not data.raw is Dictionary or not data.raw.has_all(["joy", "anger", "sadness", "trust"]):
		_fail("接口缺少 NPC 状态或快照。")
		return
	snapshot = data.snapshot
	var raw: Dictionary = data.raw
	%Reaction.text = "%s    ·    %s    ·    %s" % [LABELS.get(data.dominant, data.dominant),
			LABELS.get(data.action, data.action), LABELS.get(data.zone, data.zone)]
	%Values.text = "喜悦   %.3f        愤怒   %.3f        悲伤   %.3f        信任   %.3f" % [
			raw.joy, raw.anger, raw.sadness, raw.trust]
	%Status.text = "已连接    /    刚刚完成%s    /    下次互动会延续当前状态。" % EVENTS[current_event]
	if smoke:
		_check_step(raw)


func _set_busy(busy: bool) -> void:
	for button in $Layout/Controls.get_children():
		button.disabled = busy


func _fail(message: String) -> void:
	_set_busy(false)
	%Status.text = message
	if smoke:
		printerr(message)
		get_tree().quit(1)


func _check_step(raw: Dictionary) -> void:
	print(current_event, " trust=", raw.trust, " anger=", raw.anger)
	if current_event == "betrayal" and raw.trust >= previous.trust:
		_fail("背叛后信任未下降")
	elif current_event == "idle":
		if raw.anger >= previous.anger:
			_fail("休息后愤怒未下降")
		else:
			print("Godot HTTP smoke OK")
			get_tree().quit(0)
	else:
		previous = raw
		_step.call_deferred("betrayal" if current_event == "gift" else "idle")
