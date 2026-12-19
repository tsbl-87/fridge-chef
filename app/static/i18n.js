(() => {
  "use strict";

  const STORAGE_KEY = "fridgechef_language";
  const LANGS = [
    "zh-CN", "zh-TW", "en", "es", "ja", "ko", "fr", "de", "it", "pt",
    "ru", "ar", "hi", "th", "vi", "id", "tr", "nl", "pl", "sv", "uk", "cs", "da",
  ];
  const EN = {
    "FridgeChef 健康饮食管家": "FridgeChef Diet & Health Assistant",
    "FridgeChef · 让冰箱里的食材都有下一顿": "FridgeChef · Every fridge ingredient deserves its next meal",
    "健康饮食管家": "Diet & Health Assistant",
    "把冰箱里的剩菜，变成今晚的一桌饭。": "Turn fridge leftovers into tonight’s dinner.",
    "健身档案": "Fitness profile",
    "菜谱步骤朗读": "Read recipe steps",
    "设置": "Settings",
    "退出登录": "Log out",
    "返回聊天": "Back to chat",
    "从这里开始": "Start here",
    "登录你的冰箱": "Sign in to your fridge",
    "登录后，冰箱食材、聊天记录和推荐都只属于你。": "Once you sign in, your fridge items, chats and recommendations are only yours.",
    "登录或注册": "Log in or sign up",
    "登录": "Log in",
    "注册新账号": "Create an account",
    "注册并进入": "Sign up and enter",
    "用户名": "Username",
    "例如：小胜": "e.g. Xiaosheng",
    "1~20 个字，可以取中文名。": "1–20 characters; Chinese names are fine.",
    "密码": "Password",
    "至少 8 位": "At least 8 characters",
    "至少 8 位，最多 72 位。": "8 to 72 characters.",
    "今天，冰箱里有什么？": "What’s in the fridge today?",
    "自动朗读": "Auto read aloud",
    "停止朗读": "Stop reading",
    "新对话": "New chat",
    "快捷问题": "Quick prompts",
    "看看冰箱": "Check the fridge",
    "今天吃什么": "What should I eat?",
    "我想吃牛肉土豆": "Beef and potato ideas",
    "增肌练什么": "Muscle-building workout",
    "今日健身建议": "Today’s fitness advice",
    "选健身目标": "Choose fitness goals",
    "医疗健康": "Medical health",
    "聊天消息": "Chat messages",
    "还没开始聊": "No messages yet",
    "先问一句「今天吃什么」，或者直接说冰箱里有什么食材。": "Ask “What should I eat?” or tell me what’s in the fridge.",
    "输入消息": "Type a message",
    "比如：今天吃什么？": "e.g. What should I eat today?",
    "按住说话，松开结束": "Hold to talk, release to finish",
    "按住说话": "Hold to talk",
    "发送": "Send",
    "营养数字是估算，仅供参考，不构成医疗建议。食材请确保新鲜、彻底加热。": "Nutrition figures are estimates for reference only, not medical advice. Keep food fresh and cook it thoroughly.",
    "健身档案 · FridgeChef": "Fitness profile · FridgeChef",
    "健身档案页面导航": "Fitness profile navigation",
    "正在读取你的健身档案…": "Loading your fitness profile…",
    "重新加载": "Reload",
    "把身体数据记成一张底账": "Keep a record of your body data",
    "填一次年龄、身高、体重和活动量，FridgeChef 会按 Mifflin-St Jeor 估算你每天的热量和蛋白质目标。「健身 / 普通 / 医疗健康」的方向和目标在聊天里设置，这里帮你记身体数据和看结果。": "Enter age, height, weight and activity once. FridgeChef estimates your daily calorie and protein targets with the Mifflin-St Jeor equation. Set Fitness / Normal / Medical health and goals in chat; this page keeps your data and shows the results.",
    "填写健身档案": "Fill in fitness profile",
    "身体数据": "Body data",
    "性别": "Sex",
    "请选择": "Please choose",
    "男": "Male",
    "女": "Female",
    "年龄": "Age",
    "例如 25": "e.g. 25",
    "身高（cm）": "Height (cm)",
    "例如 175": "e.g. 175",
    "体重（kg）": "Weight (kg)",
    "例如 70": "e.g. 70",
    "日常活动量": "Daily activity",
    "久坐，几乎不运动": "Sedentary, little exercise",
    "轻度活动，每周运动 1 至 2 次": "Light activity, 1–2 workouts a week",
    "中度活动，每周运动 3 至 4 次": "Moderate activity, 3–4 workouts a week",
    "活跃，每周运动 5 至 6 次": "Active, 5–6 workouts a week",
    "非常活跃，每天训练或体力工作": "Very active, daily training or physical work",
    "目标体重（kg，可选）": "Goal weight (kg, optional)",
    "例如 65": "e.g. 65",
    "现在的饮食方向": "Current direction",
    "去聊天里改": "Change in chat",
    "还没设置": "Not set yet",
    "在聊天里点「选健身目标」，可以选健身、普通或医疗健康；健身可多选目标。": "Tap “Choose fitness goals” in chat to pick Fitness, Normal or Medical health; fitness lets you select several goals.",
    "保存档案并计算目标": "Save profile and calculate targets",
    "计算结果": "Results",
    "每天吃多少": "How much to eat daily",
    "档案保存后，这里会算出你的 BMR、TDEE、每天的热量和蛋白质目标。": "After you save, your BMR, TDEE, daily calories and protein targets appear here.",
    "kcal / 天": "kcal / day",
    "基础代谢 BMR": "Basal metabolism BMR",
    "每日消耗 TDEE": "Daily expenditure TDEE",
    "蛋白质目标": "Protein target",
    "FridgeChef · 先记下来，再慢慢调整": "FridgeChef · Write it down, then adjust slowly",
    "菜谱详情 · FridgeChef": "Recipe · FridgeChef",
    "菜谱页面导航": "Recipe navigation",
    "正在加载菜谱…": "Loading recipe…",
    "菜谱详情": "Recipe details",
    "菜谱信息": "Recipe information",
    "用料": "Ingredients",
    "步骤": "Steps",
    "听步骤": "Listen to steps",
    "开始朗读": "Start reading",
    "暂停": "Pause",
    "下一步": "Next step",
    "FridgeChef · 做菜的时候，让小胜念给你听": "FridgeChef · Let it read the steps while you cook",
    "设置 · FridgeChef": "Settings · FridgeChef",
    "设置页面导航": "Settings navigation",
    "把习惯调成你的": "Make it yours",
    "语言和语言播报会保存在这台设备上，下次打开还会记得。": "Language and voice settings are saved on this device and remembered next time.",
    "语言": "Language",
    "搜索语言": "Search languages",
    "没有匹配的语言": "No languages found",
    "选择界面文字和语音播报使用的语言。": "Choose the language for the interface.",
    "语言播报": "Voice playback",
    "控制助手回复和菜谱步骤的语音播报。": "Control voice playback for assistant replies and recipe steps.",
    "开启语音播报": "Turn on voice playback",
    "默认开启。": "On by default.",
    "播报音量": "Volume",
    "当前模式": "Current mode",
    "普通（默认）": "Normal (default)",
    "默认是普通模式。要切换健身或医疗健康，去聊天里说「选健身目标」或「医疗健康」。": "Normal is the default. To switch to Fitness or Medical health, say “Choose fitness goals” or “Medical health” in chat.",
    "去聊天里切换模式": "Change mode in chat",
    "FridgeChef · 语言、播报和模式，都可以自己选": "FridgeChef · Language, voice and mode, your way",
    "运行模式": "Runtime mode",
    "本地离线": "Offline on this device",
    "页面、菜谱、对话规则和设置都在本机运行，不调用外部大模型、联网搜索或在线资源。": "Pages, recipes, chat rules and settings run on this computer. No external model, web search or online resource is called.",
    "当前离线": "You are offline",
    "页面已打开，但暂时无法使用 FridgeChef": "The page is open, but FridgeChef is temporarily unavailable",
    "FridgeChef 需要联网才能使用。请连接网络后再试；恢复后页面会自动解锁。": "FridgeChef needs an internet connection to work. Connect to the internet and try again; the page unlocks automatically when connectivity returns.",
    "重新检测": "Check again",
    "正在检测网络…": "Checking the network…",
    "仍然无法连接网络，请检查网络设置后再试。": "Still can’t reach the internet. Check your network settings and try again.",
    "需要联网": "Internet required",
    "页面可以离线打开，但需要连接网络后才能使用。断网时所有功能会暂时不可用，恢复网络后自动恢复。": "The page can open offline, but FridgeChef needs an internet connection to work. All features are unavailable while offline and resume automatically when connectivity returns.",
    "设置已保存。": "Settings saved.",
    "普通": "Normal",
    "健身": "Fitness",
    "普通：按维持热量吃": "Normal: eat at maintenance calories",
    "不设健身目标。要换成健身或改目标，去聊天里说「选健身目标」。": "No fitness goals. To switch to Fitness or change goals, say “Choose fitness goals” in chat.",
    "不设健身目标，不诊断、不开药，不能替代医生。要改方向，去聊天里说「选健身目标」。": "No fitness goals. No diagnosis, prescriptions or replacement for a doctor. To change direction, say “Choose fitness goals” in chat.",
    "医疗健康：按 TDEE 估算": "Medical health: estimated with TDEE",
    "健身 / 普通 / 医疗健康": "Fitness / Normal / Medical health",
    "默认是普通模式。要切换健身或医疗健康，去聊天里说「选择健身目标」或「医疗健康」。": "Normal is the default. To switch to Fitness or Medical health, say “Choose fitness goals” or “Medical health” in chat.",
    "当前已选健身目标；要改目标，去聊天里说「选择健身目标」。": "Fitness goals are selected; to change them, say “Choose fitness goals” in chat.",
    "只做健康信息参考，不诊断、不开药、不能替代医生。要改模式，去聊天里说「医疗健康」或「选择健身目标」。": "General health information only; no diagnosis, prescriptions or replacement for a doctor. To change mode, say “Medical health” or “Choose fitness goals” in chat.",
  };
  const ES = {
    "FridgeChef 健康饮食管家": "FridgeChef Asistente de Dieta y Salud",
    "FridgeChef · 让冰箱里的食材都有下一顿": "FridgeChef · Cada ingrediente tiene su próxima comida",
    "健康饮食管家": "Asistente de Dieta y Salud",
    "把冰箱里的剩菜，变成今晚的一桌饭。": "Convierte las sobras de la nevera en la cena de hoy.",
    "健身档案": "Perfil de fitness",
    "菜谱步骤朗读": "Leer pasos de la receta",
    "设置": "Ajustes",
    "退出登录": "Cerrar sesión",
    "返回聊天": "Volver al chat",
    "从这里开始": "Empieza aquí",
    "登录你的冰箱": "Inicia sesión en tu nevera",
    "登录后，冰箱食材、聊天记录和推荐都只属于你。": "Al iniciar sesión, tus ingredientes, conversaciones y recomendaciones serán solo tuyos.",
    "登录或注册": "Iniciar sesión o registrarse",
    "登录": "Iniciar sesión",
    "注册新账号": "Crear una cuenta",
    "注册并进入": "Registrarse y entrar",
    "用户名": "Nombre de usuario",
    "例如：小胜": "p. ej.: Xiaosheng",
    "1~20 个字，可以取中文名。": "De 1 a 20 caracteres; los nombres en chino son válidos.",
    "密码": "Contraseña",
    "至少 8 位": "Al menos 8 caracteres",
    "至少 8 位，最多 72 位。": "Entre 8 y 72 caracteres.",
    "今天，冰箱里有什么？": "¿Qué hay hoy en la nevera?",
    "自动朗读": "Leer en voz alta",
    "停止朗读": "Detener lectura",
    "新对话": "Nueva conversación",
    "快捷问题": "Preguntas rápidas",
    "看看冰箱": "Ver la nevera",
    "今天吃什么": "¿Qué como hoy?",
    "我想吃牛肉土豆": "Quiero ternera y patata",
    "增肌练什么": "Entrenamiento para ganar músculo",
    "今日健身建议": "Consejo de fitness de hoy",
    "选健身目标": "Elegir objetivos de fitness",
    "医疗健康": "Salud médica",
    "聊天消息": "Mensajes del chat",
    "还没开始聊": "Aún no hay mensajes",
    "先问一句「今天吃什么」，或者直接说冰箱里有什么食材。": "Pregunta «¿Qué como hoy?» o dime qué hay en la nevera.",
    "输入消息": "Escribe un mensaje",
    "比如：今天吃什么？": "p. ej.: ¿Qué como hoy?",
    "按住说话，松开结束": "Mantén pulsado para hablar; suelta para terminar",
    "按住说话": "Mantén para hablar",
    "发送": "Enviar",
    "营养数字是估算，仅供参考，不构成医疗建议。食材请确保新鲜、彻底加热。": "Las cifras nutricionales son estimaciones solo como referencia, no son consejo médico. Mantén la comida fresca y cocínala bien.",
    "健身档案 · FridgeChef": "Perfil de fitness · FridgeChef",
    "健身档案页面导航": "Navegación del perfil de fitness",
    "正在读取你的健身档案…": "Cargando tu perfil de fitness…",
    "重新加载": "Recargar",
    "把身体数据记成一张底账": "Lleva un registro de tus datos corporales",
    "填一次年龄、身高、体重和活动量，FridgeChef 会按 Mifflin-St Jeor 估算你每天的热量和蛋白质目标。「健身 / 普通 / 医疗健康」的方向和目标在聊天里设置，这里帮你记身体数据和看结果。": "Introduce una vez edad, altura, peso y actividad. FridgeChef estima tus objetivos diarios de calorías y proteínas con Mifflin-St Jeor. Elige Fitness / Normal / Salud médica y tus objetivos en el chat; esta página guarda tus datos y muestra los resultados.",
    "填写健身档案": "Completar perfil de fitness",
    "身体数据": "Datos corporales",
    "性别": "Sexo",
    "请选择": "Elige",
    "男": "Hombre",
    "女": "Mujer",
    "年龄": "Edad",
    "例如 25": "p. ej. 25",
    "身高（cm）": "Altura (cm)",
    "例如 175": "p. ej. 175",
    "体重（kg）": "Peso (kg)",
    "例如 70": "p. ej. 70",
    "日常活动量": "Actividad diaria",
    "久坐，几乎不运动": "Sedentario, casi sin ejercicio",
    "轻度活动，每周运动 1 至 2 次": "Actividad ligera, 1–2 entrenamientos por semana",
    "中度活动，每周运动 3 至 4 次": "Actividad moderada, 3–4 entrenamientos por semana",
    "活跃，每周运动 5 至 6 次": "Activo, 5–6 entrenamientos por semana",
    "非常活跃，每天训练或体力工作": "Muy activo, entrenamiento o trabajo físico diario",
    "目标体重（kg，可选）": "Peso objetivo (kg, opcional)",
    "例如 65": "p. ej. 65",
    "现在的饮食方向": "Dirección actual",
    "去聊天里改": "Cambiar en el chat",
    "还没设置": "Aún sin definir",
    "在聊天里点「选健身目标」，可以选健身、普通或医疗健康；健身可多选目标。": "Pulsa «Elegir objetivos de fitness» en el chat para elegir Fitness, Normal o Salud médica; en Fitness puedes elegir varios objetivos.",
    "保存档案并计算目标": "Guardar perfil y calcular objetivos",
    "计算结果": "Resultados",
    "每天吃多少": "¿Cuánto comer al día?",
    "档案保存后，这里会算出你的 BMR、TDEE、每天的热量和蛋白质目标。": "Al guardar, aquí verás tu BMR, TDEE, calorías y objetivo de proteínas diarios.",
    "kcal / 天": "kcal / día",
    "基础代谢 BMR": "Metabolismo basal BMR",
    "每日消耗 TDEE": "Gasto diario TDEE",
    "蛋白质目标": "Objetivo de proteínas",
    "FridgeChef · 先记下来，再慢慢调整": "FridgeChef · Anótalo y ajústalo poco a poco",
    "菜谱详情 · FridgeChef": "Receta · FridgeChef",
    "菜谱页面导航": "Navegación de la receta",
    "正在加载菜谱…": "Cargando receta…",
    "菜谱详情": "Detalles de la receta",
    "菜谱信息": "Información de la receta",
    "用料": "Ingredientes",
    "步骤": "Pasos",
    "听步骤": "Escuchar los pasos",
    "开始朗读": "Iniciar lectura",
    "暂停": "Pausar",
    "下一步": "Siguiente paso",
    "FridgeChef · 做菜的时候，让小胜念给你听": "FridgeChef · Deja que te lea los pasos mientras cocinas",
    "设置 · FridgeChef": "Ajustes · FridgeChef",
    "设置页面导航": "Navegación de ajustes",
    "把习惯调成你的": "Hazlo a tu medida",
    "语言和语言播报会保存在这台设备上，下次打开还会记得。": "El idioma y la narración se guardan en este dispositivo y se recuerdan la próxima vez.",
    "语言": "Idioma",
    "搜索语言": "Buscar idiomas",
    "没有匹配的语言": "No se encontraron idiomas",
    "选择界面文字和语音播报使用的语言。": "Elige el idioma de la interfaz.",
    "语言播报": "Narración de voz",
    "控制助手回复和菜谱步骤的语音播报。": "Controla la narración de las respuestas del asistente y de los pasos de las recetas.",
    "开启语音播报": "Activar narración de voz",
    "默认开启。": "Activada por defecto.",
    "播报音量": "Volumen",
    "当前模式": "Modo actual",
    "普通（默认）": "Normal (predeterminado)",
    "默认是普通模式。要切换健身或医疗健康，去聊天里说「选健身目标」或「医疗健康」。": "El modo Normal es el predeterminado. Para cambiar a Fitness o Salud médica, di «Elegir objetivos de fitness» o «Salud médica» en el chat.",
    "去聊天里切换模式": "Cambiar modo en el chat",
    "FridgeChef · 语言、播报和模式，都可以自己选": "FridgeChef · Idioma, voz y modo, a tu manera",
    "运行模式": "Modo de ejecución",
    "本地离线": "Sin conexión en este equipo",
    "页面、菜谱、对话规则和设置都在本机运行，不调用外部大模型、联网搜索或在线资源。": "Las páginas, recetas, reglas de chat y ajustes funcionan en este equipo. No se llama a ningún modelo externo, búsqueda web ni recurso en línea.",
    "当前离线": "Sin conexión",
    "页面已打开，但暂时无法使用 FridgeChef": "La página está abierta, pero FridgeChef no está disponible temporalmente",
    "FridgeChef 需要联网才能使用。请连接网络后再试；恢复后页面会自动解锁。": "FridgeChef necesita conexión a internet para funcionar. Conecta la red e inténtalo de nuevo; la página se desbloquea automáticamente cuando vuelve la conexión.",
    "重新检测": "Comprobar de nuevo",
    "正在检测网络…": "Comprobando la conexión…",
    "仍然无法连接网络，请检查网络设置后再试。": "Seguimos sin conexión a internet. Revisa la configuración de red e inténtalo de nuevo.",
    "需要联网": "Requiere internet",
    "页面可以离线打开，但需要连接网络后才能使用。断网时所有功能会暂时不可用，恢复网络后自动恢复。": "La página se puede abrir sin conexión, pero FridgeChef necesita internet para funcionar. Todas las funciones no están disponibles mientras no hay conexión y se recuperan automáticamente al volver.",
    "设置已保存。": "Ajustes guardados.",
    "普通": "Normal",
    "健身": "Fitness",
    "普通：按维持热量吃": "Normal: come según tu mantenimiento",
    "不设健身目标。要换成健身或改目标，去聊天里说「选健身目标」。": "Sin objetivos de fitness. Para cambiar a Fitness o modificar objetivos, di «Elegir objetivos de fitness» en el chat.",
    "不设健身目标，不诊断、不开药，不能替代医生。要改方向，去聊天里说「选健身目标」。": "Sin objetivos de fitness. No diagnóstica, no receta medicación ni sustituye a un médico. Para cambiar de dirección, di «Elegir objetivos de fitness» en el chat.",
    "医疗健康：按 TDEE 估算": "Salud médica: estimación con TDEE",
    "健身 / 普通 / 医疗健康": "Fitness / Normal / Salud médica",
    "默认是普通模式。要切换健身或医疗健康，去聊天里说「选择健身目标」或「医疗健康」。": "El modo Normal es el predeterminado. Para cambiar a Fitness o Salud médica, di «Elegir objetivos de fitness» o «Salud médica» en el chat.",
    "当前已选健身目标；要改目标，去聊天里说「选择健身目标」。": "Ya tienes objetivos de fitness; para cambiarlos, di «Elegir objetivos de fitness» en el chat.",
    "只做健康信息参考，不诊断、不开药，不能替代医生。要改模式，去聊天里说「医疗健康」或「选择健身目标」。": "Solo información general de salud; no diagnostica, no receta medicación ni sustituye a un médico. Para cambiar de modo, di «Salud médica» o «Elegir objetivos de fitness» en el chat.",
  };
  Object.assign(EN, {"我的数据":"My data","导出你的档案、记录与聊天，或永久删除账号及其个人数据。删除后无法恢复。":"Export your profile, records and chats, or permanently delete your account and personal data. Deletion cannot be undone.","导出我的数据":"Export my data","删除账号":"Delete account","请先登录后再导出。":"Please sign in before exporting.","正在准备导出文件…":"Preparing your export…","导出失败，请稍后再试。":"Export failed. Please try again later.","数据已导出；文件仅保存在你的设备上。":"Your data has been exported; the file is saved only on your device.","请先登录后再删除账号。":"Please sign in before deleting your account.","删除账号会永久清除你的档案、记录和聊天，无法恢复。请输入当前密码确认：":"Deleting your account permanently removes your profile, records and chats. This cannot be undone. Enter your current password to confirm:","未输入密码，账号未删除。":"No password was entered. Your account was not deleted.","最后一次确认：确定永久删除账号吗？":"Final confirmation: permanently delete your account?","正在删除账号…":"Deleting your account…","删除失败，请稍后再试。":"Deletion failed. Please try again later.","账号已删除。即将返回登录页。":"Your account has been deleted. Returning to the sign-in page."});
  const dictionaries = { "zh-CN": {}, en: EN, es: ES, ...(window.FridgeChefLocales || {}) };
  Object.assign(EN, {
    "把今天吃明白，把身体照顾好。": "Know what you eat today. Care for your body.",
    "今天，怎么吃更合适？": "How should we eat better today?",
    "告诉我手边的食材、口味或健康目标，我来帮你把这顿饭安排明白。": "Tell me what you have, what you like, or your health goal, and I’ll help sort out this meal.",
    "比如：今天怎么吃更合适？": "e.g. What would be a better way to eat today?",
    "FridgeChef · 每一餐都算数": "FridgeChef · Every meal counts",
    "健康总览": "Health overview",
    "登录你的健康饮食档案": "Sign in to your healthy eating profile",
    "今天，吃得怎么样": "How did today’s eating go?",
    "从吃了什么到身体变化，都放在这一页。记下一餐后，今天的进度会立刻更新。": "From what you ate to how your body changes, it is all on one page. Log a meal and today’s progress updates immediately.",
    "每一餐都算数": "Every meal counts",
    "打开导航": "Open navigation",
    "关闭导航": "Close navigation",
    "FridgeChef 健康饮食管家 首页": "FridgeChef Healthy Eating Manager home",
    "更多工具": "More tools",
    "对话方式": "Conversation mode",
    "对话": "Chat",
    "计划": "Plan",
    "说说今天吃了什么，或现在想吃什么…": "Tell me what you ate today, or what you feel like eating…",
    "说说你的饮食目标、忌口和今天的安排…": "Tell me your food goals, dietary limits and today's schedule…",
    "更多问法": "More prompts",
    "安排今天的三餐": "Plan today's meals",
    "减脂怎么吃": "How to eat for fat loss",
    "列采购清单": "Make a shopping list",
    "营养什么": "Nutrition check",
    "登录后，你的食材、饮食目标、聊天记录和收藏都只属于你。": "Once you sign in, your ingredients, food goals, chats and favorites belong only to you.",
  });
  Object.assign(ES, {
    "把今天吃明白，把身体照顾好。": "Entiende lo que comes hoy y cuida tu cuerpo.",
    "今天，怎么吃更合适？": "¿Cómo podemos comer mejor hoy?",
    "告诉我手边的食材、口味或健康目标，我来帮你把这顿饭安排明白。": "Dime qué tienes, qué te gusta o cuál es tu objetivo de salud, y te ayudo a organizar esta comida.",
    "比如：今天怎么吃更合适？": "Ej.: ¿Cómo puedo comer mejor hoy?",
    "FridgeChef · 每一餐都算数": "FridgeChef · Cada comida cuenta",
    "健康总览": "Resumen de salud",
    "登录你的健康饮食档案": "Inicia sesión en tu perfil de alimentación saludable",
    "今天，吃得怎么样": "¿Cómo te fue comiendo hoy?",
    "从吃了什么到身体变化，都放在这一页。记下一餐后，今天的进度会立刻更新。": "Lo que comiste y los cambios de tu cuerpo están en esta página. Registra una comida y el progreso de hoy se actualiza al instante.",
    "每一餐都算数": "Cada comida cuenta",
    "打开导航": "Abrir navegación",
    "关闭导航": "Cerrar navegación",
    "FridgeChef 健康饮食管家 首页": "Inicio de FridgeChef, gestor de alimentación saludable",
    "更多工具": "Más herramientas",
    "对话方式": "Modo de conversación",
    "对话": "Chat",
    "计划": "Plan",
    "说说今天吃了什么，或现在想吃什么…": "Cuéntame qué comiste hoy o qué te apetece comer…",
    "说说你的饮食目标、忌口和今天的安排…": "Cuéntame tus objetivos, restricciones alimentarias y tu plan de hoy…",
    "更多问法": "Más preguntas",
    "安排今天的三餐": "Planear las comidas de hoy",
    "减脂怎么吃": "Cómo comer para reducir grasa",
    "列采购清单": "Hacer la lista de compras",
    "营养什么": "Ver nutrición",
    "登录后，你的食材、饮食目标、聊天记录和收藏都只属于你。": "Al iniciar sesión, tus ingredientes, objetivos, conversaciones y favoritos son solo tuyos.",
  });

  const textState = new WeakMap();
  const attrState = new WeakMap();

  function language() {
    const saved = localStorage.getItem(STORAGE_KEY) || "zh-CN";
    return LANGS.includes(saved) ? saved : "zh-CN";
  }

  function translate(source, lang) {
    if (lang === "zh-CN") return source;
    const dict = dictionaries[lang] || {};
    const trimmed = source.trim();
    if (!trimmed) return source;
    const hit = dict[trimmed] || EN[trimmed];
    if (!hit) return source;
    return source.replace(trimmed, hit);
  }

  function translateTextNode(node, lang) {
    const value = node.nodeValue;
    let state = textState.get(node);
    if (!state || value !== state.rendered) {
      state = { source: value, rendered: value };
      textState.set(node, state);
    }
    const next = translate(state.source, lang);
    state.rendered = next;
    if (value !== next) node.nodeValue = next;
  }

  function translateAttribute(element, name, lang) {
    const value = element.getAttribute(name);
    if (value === null) return;
    let stateMap = attrState.get(element);
    if (!stateMap) {
      stateMap = {};
      attrState.set(element, stateMap);
    }
    let state = stateMap[name];
    if (!state || value !== state.rendered) {
      state = { source: value, rendered: value };
      stateMap[name] = state;
    }
    const next = translate(state.source, lang);
    state.rendered = next;
    if (value !== next) element.setAttribute(name, next);
  }

  function apply() {
    const lang = language();
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || ["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(parent.tagName)) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) translateTextNode(node, lang);
    document.querySelectorAll("[placeholder], [aria-label], [title]").forEach((el) => {
      ["placeholder", "aria-label", "title"].forEach((name) => translateAttribute(el, name, lang));
    });
  }

  function setLanguage(lang) {
    const next = LANGS.includes(lang) ? lang : "zh-CN";
    localStorage.setItem(STORAGE_KEY, next);
    apply();
    window.dispatchEvent(new CustomEvent("fridgechef:languagechanged", { detail: { language: next } }));
  }

  function t(source) {
    return translate(source, language());
  }

  window.FridgeChefI18n = {
    apply, setLanguage, getLanguage: language, t, dictionaries, languageCodes: LANGS,
  };

  function start() {
    apply();
    let scheduled = false;
    const observer = new MutationObserver(() => {
      if (scheduled) return;
      scheduled = true;
      window.requestAnimationFrame(() => {
        scheduled = false;
        apply();
      });
    });
    observer.observe(document.documentElement, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ["placeholder", "aria-label", "title"],
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
})();
