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
    "对话记录": "Conversations",
    "思考中…": "Thinking…",
    "正在思考…": "Thinking…",
    "后台思考中…": "Thinking in the background…",
    "已完成": "Done",
    "已中断": "Interrupted",
    "上一条回复没有完成": "Previous reply did not finish",
    "可能是切换页面或网络中断打断了生成。直接再问一次就行，不用等。": "It may have been interrupted by switching pages or a network drop. Just ask again.",
    "这条回复正在后台生成，切页或刷新也不会中断，完成后会自动出现。": "This reply is being generated in the background; switching pages or refreshing won't interrupt it, and it will appear automatically when done.",
    "后台生成时间较长，稍后刷新页面即可看到完整回复。": "Background generation is taking a while; refresh the page later to see the full reply.",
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
    "这是一份初始参考值（21–22 岁男性、身高 175–185 cm、体重 120–140 kg，取区间中值估算），不代表你的身体数据；请按实际修改后再参考热量与蛋白质目标。": "These are starter reference values (male, 21–22 years, 175–185 cm, 120–140 kg, estimated from the middle of the range), not your real body data. Update them before relying on the calorie and protein targets.",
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
    "本地离线": "Online / AI optional (per config)",
    "页面、菜谱、对话规则和设置都在本机运行，不调用外部大模型、联网搜索或在线资源。": "Pages, recipes, chat rules and settings can be used on this device. If an administrator configures AI, web search or vision services, using those features contacts external providers. The app is not fully offline.",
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
    "对话记录": "Conversaciones",
    "思考中…": "Pensando…",
    "正在思考…": "Pensando…",
    "后台思考中…": "Pensando en segundo plano…",
    "已完成": "Completado",
    "已中断": "Interrumpido",
    "上一条回复没有完成": "La respuesta anterior no terminó",
    "可能是切换页面或网络中断打断了生成。直接再问一次就行，不用等。": "Puede haberse interrumpido al cambiar de página o por un corte de red. Vuelve a preguntar.",
    "这条回复正在后台生成，切页或刷新也不会中断，完成后会自动出现。": "Esta respuesta se está generando en segundo plano; cambiar de página o recargar no la interrumpe y aparecerá automáticamente al terminar.",
    "后台生成时间较长，稍后刷新页面即可看到完整回复。": "La generación en segundo plano está tardando; recarga la página más tarde para ver la respuesta completa.",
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
    "这是一份初始参考值（21–22 岁男性、身高 175–185 cm、体重 120–140 kg，取区间中值估算），不代表你的身体数据；请按实际修改后再参考热量与蛋白质目标。": "Son valores de referencia iniciales (hombre de 21–22 años, 175–185 cm, 120–140 kg, estimados con el punto medio del rango), no tus datos reales. Modifícalos antes de basarte en los objetivos de calorías y proteínas.",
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
    "本地离线": "Online / AI optional (per config)",
    "页面、菜谱、对话规则和设置都在本机运行，不调用外部大模型、联网搜索或在线资源。": "Pages, recipes, chat rules and settings can be used on this device. If an administrator configures AI, web search or vision services, using those features contacts external providers. The app is not fully offline.",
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
  };
  Object.assign(EN, {"我的数据":"My data","导出你的档案、记录与聊天，或永久删除账号及其个人数据。删除后无法恢复。":"Export your profile, records and chats, or permanently delete your account and personal data. Deletion cannot be undone.","导出我的数据":"Export my data","删除账号":"Delete account","请先登录后再导出。":"Please sign in before exporting.","正在准备导出文件…":"Preparing your export…","导出失败，请稍后再试。":"Export failed. Please try again later.","数据已导出；文件仅保存在你的设备上。":"Your data has been exported; the file is saved only on your device.","请先登录后再删除账号。":"Please sign in before deleting your account.","删除账号会永久清除你的档案、记录和聊天，无法恢复。请输入当前密码确认：":"Deleting your account permanently removes your profile, records and chats. This cannot be undone. Enter your current password to confirm:","未输入密码，账号未删除。":"No password was entered. Your account was not deleted.","最后一次确认：确定永久删除账号吗？":"Final confirmation: permanently delete your account?","正在删除账号…":"Deleting your account…","删除失败，请稍后再试。":"Deletion failed. Please try again later.","账号已删除。即将返回登录页。":"Your account has been deleted. Returning to the sign-in page."});
  const dictionaries = { "zh-CN": {}, en: EN, es: ES, ...(window.FridgeChefLocales || {}) };

  // 按语言懒加载：20 个外部语种拆成 /static/locales/<code>.js，locales.js 仅在页面解析时
  // 同步引导当前保存的语言；运行时首次切换语种则由 ensureLocale 动态注入脚本。
  const localeScriptLoading = Object.create(null);

  function hasLocale(lang) {
    return lang === "zh-CN" || Object.prototype.hasOwnProperty.call(dictionaries, lang);
  }

  function ensureLocale(lang) {
    if (hasLocale(lang)) return Promise.resolve();
    if (localeScriptLoading[lang]) return localeScriptLoading[lang];
    localeScriptLoading[lang] = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/static/locales/" + lang + ".js";
      script.async = true;
      script.onload = () => {
        const store = window.FridgeChefLocales || {};
        if (store[lang] && typeof store[lang] === "object") {
          dictionaries[lang] = store[lang];
          hasLocale(lang) ? resolve() : reject(new Error("locale data missing: " + lang));
        } else {
          delete localeScriptLoading[lang];
          reject(new Error("locale data missing: " + lang));
        }
      };
      script.onerror = () => {
        delete localeScriptLoading[lang];
        reject(new Error("failed to load locale: " + lang));
      };
      (document.head || document.documentElement).appendChild(script);
    });
    return localeScriptLoading[lang];
  }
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
  Object.assign(EN, {
    "跳到主要内容": "Skip to main content",
    "常用工具导航": "Quick tools navigation",
    "识图与录入": "Photo recognition and entry",
    "慢病规则": "Chronic condition rules",
    "周报": "Weekly report",
    "我的冰箱": "My fridge",
    "购物清单": "Shopping list",
    "制定菜谱": "Create a recipe",
    "我的菜谱": "My recipes",
    "我的收藏": "My favorites",
    "更细一点的今日记录": "A closer look at today",
    "营养素、均衡度、慢病提醒与运动消耗": "Nutrients, balance, chronic-condition reminders, and exercise burn",
    "摄入标准：": "Intake standard:",
    "运动名称": "Exercise name",
    "例如：快走": "e.g. brisk walking",
    "时长（分钟）": "Duration (minutes)",
    "强度": "Intensity",
    "消耗千卡（可空，自动估算）": "Calories burned (optional, auto-estimated)",
    "记下这次运动": "Log this workout",
    "营养下限和慢病提醒是通用参考；不构成医学建议，也不替代医生或营养师。": "Nutrition minimums and chronic-condition reminders are general references, not medical advice, and do not replace a doctor or dietitian.",
    "按目标搭配": "Match your goals",
    "今天 / 这周的餐单": "Meal plan for today / this week",
    "按你的目标、口味、收藏与慢病标签选菜；训练日参考热量 +150 kcal、碳水占比提高，并安排练后加餐。只为估算参考。": "Meals are chosen from your goals, tastes, favorites, and chronic-condition tags. Training-day targets add 150 kcal, raise the carbohydrate share, and include a post-workout snack. Estimates only.",
    "休息日单日餐单": "Rest-day single-day meal plan",
    "训练日单日餐单": "Training-day single-day meal plan",
    "一周 7 天食谱": "7-day weekly meal plan",
    "拍照识别与录入 · FridgeChef": "Photo recognition and entry · FridgeChef",
    "拍照识别与录入": "Photo recognition and entry",
    "拍下来，交给小胜": "Take a photo and let Xiaosheng help",
    "营养标签、食材新鲜度、餐盘照片与 10 秒内的用餐短视频都可以在这里识别。识别结果是估算，保存前可核对并修改；疑似变质的食材不要食用。": "Nutrition labels, ingredient freshness, plate photos, and meal videos up to 10 seconds can be recognized here. Results are estimates; review and edit them before saving. Do not eat food that may have spoiled.",
    "我已知悉并同意：上传的照片或视频会发送至第三方视觉模型处理。": "I understand and agree: uploaded photos or videos will be sent to a third-party vision model for processing.",
    "未勾选时，下方四类识别按钮都不会发送请求；识别结果保存前可核对/修改。": "Until this box is checked, none of the four recognition buttons will send a request. You can review and edit results before saving.",
    "营养标签 OCR": "Nutrition label OCR",
    "预包装食品营养表": "Packaged food nutrition label",
    "拍营养成分表，按每 100g 解析，再按你实际吃的克数折算。缺失的营养素会用菜名估算补齐；识别后可核对/修改菜名、餐次、份量及营养值再保存。": "Photograph the nutrition label; values are parsed per 100 g and scaled to the amount you ate. Missing nutrients are filled in from the dish name. After recognition you can review or edit the dish name, meal, serving, and nutrients before saving.",
    "营养成分表照片（JPG / PNG / WebP）": "Nutrition label photo (JPG / PNG / WebP)",
    "食用量（克）": "Serving amount (g)",
    "餐次": "Meal",
    "加餐": "Snack",
    "早餐": "Breakfast",
    "午餐": "Lunch",
    "晚餐": "Dinner",
    "食品名称（可空，识别不出时自己填）": "Food name (optional; enter it if recognition cannot read it)",
    "识别营养表": "Recognize nutrition label",
    "保存前核对/修改": "Review / edit before saving",
    "菜名": "Dish name",
    "本次份量（克）": "This serving (g)",
    "本次热量（kcal）": "Calories this serving (kcal)",
    "蛋白质（g）": "Protein (g)",
    "碳水（g）": "Carbs (g)",
    "脂肪（g）": "Fat (g)",
    "钠（mg）": "Sodium (mg)",
    "添加糖（g）": "Added sugar (g)",
    "确认并记入饮食记录": "Confirm and add to meal log",
    "食材新鲜度": "Ingredient freshness",
    "看看食材还新不新鲜": "See how fresh an ingredient is",
    "只根据照片外观给出分级、食用与保存建议和大致剩余天数；不能替代闻气味、摸质地和核对保质期。识别后可核对/修改名称、数量、单位和是否加入冰箱。": "Grading, eating advice, storage tips, and rough remaining days are based only on appearance; always smell, touch, and check the expiry date. After recognition you can review or edit the name, quantity, unit, and whether to add it to the fridge.",
    "食材照片（蔬菜 / 肉类）": "Ingredient photo (vegetables / meat)",
    "数量": "Quantity",
    "单位": "Unit",
    "识别新鲜度": "Check freshness",
    "保存名称": "Name to save",
    "保存数量": "Quantity to save",
    "保存单位": "Unit to save",
    "加入我的冰箱": "Add to my fridge",
    "一键加入我的冰箱": "Add to my fridge",
    "短视频整餐": "Meal from short video",
    "10 秒内的用餐视频": "Meal video up to 10 seconds",
    "最多抽 5 个关键帧并去重，再识别整餐；同名菜品取平均，不同菜品求和。需要本机有 ffmpeg。识别后可核对/修改菜名、餐次、份量和四项宏量营养再保存。": "Up to five keyframes are extracted and deduplicated, then the whole meal is recognized; repeated dishes are averaged and different dishes are summed. ffmpeg is required on this computer. After recognition you can review or edit the dish name, meal, servings, and four macronutrients before saving.",
    "用餐短视频（MP4 / WebM / MOV，≤10 秒，≤40MB）": "Meal video (MP4 / WebM / MOV, up to 10 s and 40 MB)",
    "识别整餐": "Recognize whole meal",
    "份量（份）": "Servings",
    "总热量（kcal）": "Total calories (kcal)",
    "保存为这一餐": "Save as this meal",
    "餐盘照片记一餐": "Log a meal from a plate photo",
    "拍一张，先估算再入账": "Take a photo, estimate first, then log",
    "识别菜名、份量与营养，营养值为 AI 粗估（误差未校准，仅供参考）；保存前请核对/修改菜名、餐次、份量和营养值。": "Dish name, portion, and nutrients are recognized. Nutrition values are uncalibrated AI estimates (for reference only); review or edit the dish name, meal, servings, and nutrients before saving.",
    "餐盘照片（JPG / PNG / WebP，≤10MB）": "Plate photo (JPG / PNG / WebP, up to 10 MB)",
    "识别并估算": "Recognize and estimate",
    "热量（kcal）": "Calories (kcal)",
    "保存到饮食记录": "Save to meal log",
    "营养数字为估算，仅供参考，不构成医疗建议；新鲜度识别不保证食品安全。": "Nutrition figures are estimates for reference only and not medical advice. Freshness recognition does not guarantee food safety.",
    "FridgeChef · 先识别，再确认": "FridgeChef · Recognize first, then confirm",

    "操作没有成功，请稍后再试。": "Something went wrong. Please try again later.",
    "网络开小差了，请稍后再试。": "Network unavailable. Please try again later.",
    "请先登录。": "Please sign in first.",
    "饮食提醒": "Dietary reminder",
    "请先勾选同意：上传的照片或视频会发送至第三方视觉模型处理。": "Please check the consent box first: uploaded photos or videos are sent to a third-party vision model.",
    "请填写“{field}”。": "Please fill in “{field}”.",
    "“{field}”不能超过 {max} 个字符。": "“{field}” cannot exceed {max} characters.",
    "请检查“{field}”：需要填写有效数值。": "Check “{field}”: enter a valid number.",
    "请先选择一张营养成分表照片。": "Choose a nutrition label photo first.",
    "正在识别营养成分表…": "Recognizing the nutrition label…",
    "没看清营养标签，请重拍或手动输入。": "Could not read the label. Retake the photo or enter it manually.",
    "没能看清营养成分表，请把标签拍正、拍全并保证光线充足，或手动输入。": "Could not read the nutrition label clearly. Keep the label upright, fully in frame, and well lit, or enter it manually.",
    "{food} · 本次 {grams} 克": "{food} · {grams} g this serving",
    "每 100g 热量 kcal": "Calories per 100 g (kcal)",
    "每 100g 蛋白质 g": "Protein per 100 g (g)",
    "每 100g 碳水 g": "Carbs per 100 g (g)",
    "每 100g 脂肪 g": "Fat per 100 g (g)",
    "本次热量 kcal": "Calories this serving (kcal)",
    "本次蛋白质 g": "Protein this serving (g)",
    "本次碳水 g": "Carbs this serving (g)",
    "本次脂肪 g": "Fat this serving (g)",
    "本次钠 mg": "Sodium this serving (mg)",
    "本次添加糖 g": "Added sugar this serving (g)",
    "识别完成；保存前可核对/修改菜名、份量、餐次和营养值。": "Recognition complete. Review or edit the dish name, serving, meal, and nutrients before saving.",
    "识别失败，请稍后再试。": "Recognition failed. Please try again later.",
    "已记入{meal}：{dish}。": "Logged under {meal}: {dish}.",
    "已保存": "Saved",
    "保存失败，请稍后再试。": "Save failed. Please try again later.",
    "已勾选加入我的冰箱，可继续核对后保存。": "Added to fridge is checked. Review and save when ready.",
    "已取消“加入我的冰箱”；重新勾选后可保存。": "Removed from fridge. Check it again to save.",
    "请先选择一张食材照片。": "Choose an ingredient photo first.",
    "正在看食材的新鲜度…": "Checking ingredient freshness…",
    "没看清食材，请重拍或手动判断。": "Could not see the ingredient clearly. Retake the photo or judge manually.",
    "没看清食材，请重拍或手动判断；AI 新鲜度仅供参考。": "Could not see the ingredient clearly. Retake the photo or judge manually. AI freshness results are for reference only.",
    "外观看起来可食用（仍需自行确认）": "Looks edible in the photo (verify yourself)",
    "不建议食用": "Do not eat",
    "天": "days",
    "新鲜度": "Freshness",
    "评分": "Score",
    "食用建议": "Eating advice",
    "可保存天数": "Estimated keep time",
    "可信度": "Confidence",
    "保存建议：": "Storage tip: ",
    "识别完成；保存前可核对/修改名称、数量和单位。": "Recognition complete. Review or edit the name, quantity, and unit before saving.",
    "请先勾选“加入我的冰箱”，或取消本次保存。": "Check “Add to my fridge” first, or cancel this save.",
    "已加入「我的冰箱」：{name}（{quantity} {unit}）。": "Added to My fridge: {name} ({quantity} {unit}).",
    "已加入冰箱": "Added to fridge",
    "加入冰箱失败，请稍后再试。": "Could not add to the fridge. Please try again later.",
    "新鲜": "Fresh",
    "略有放置": "Slightly aged",
    "不太新鲜": "Not very fresh",
    "疑似变质": "Possibly spoiled",
    "无法确定": "Uncertain",
    "份": "servings",
    "请先选择一个 10 秒以内的用餐短视频。": "Choose a meal video of 10 seconds or less first.",
    "正在抽帧并识别整餐，可能需要十几秒…": "Extracting frames and recognizing the meal; this may take a few seconds…",
    "没从视频里认出食物，请重拍或手动记一餐。": "No food was recognized in the video. Record again or log the meal manually.",
    "识别到 {count} 样（共抽 {frames} 个去重关键帧）": "Recognized {count} items ({frames} unique keyframes)",
    "总热量 kcal": "Total calories (kcal)",
    "蛋白质 g": "Protein (g)",
    "碳水 g": "Carbs (g)",
    "脂肪 g": "Fat (g)",
    "{dish}：{calories} kcal / 蛋白 {protein} g（{frames} 帧）": "{dish}: {calories} kcal / protein {protein} g ({frames} frames)",
    "识别完成；保存前可核对/修改菜名、餐次、份量和营养值。": "Recognition complete. Review or edit the dish name, meal, servings, and nutrients before saving.",
    "视频识别失败，请稍后再试。": "Video recognition failed. Please try again later.",
    "请先选择一张餐盘照片。": "Choose a plate photo first.",
    "正在识别和估算…": "Recognizing and estimating…",
    "没认出食物，请重拍或手动输入。": "No food recognized. Retake the photo or enter it manually.",
    "没认出食物，请重拍或手动输入": "No food recognized. Retake the photo or enter it manually.",
    "热量 kcal": "Calories (kcal)",
    "纤维 g": "Fiber (g)",
    "钠 mg": "Sodium (mg)",
    "GI 估算": "Estimated GI",
    "视频整餐": "Video meal",

    "慢病饮食规则 · FridgeChef": "Chronic diet rules · FridgeChef",
    "慢病饮食规则": "Chronic diet rules",
    "把你的忌口，变成每餐的提醒": "Turn your dietary restrictions into reminders for every meal",
    "勾选你的慢病标签后，记录饮食、制定食谱和餐前校验都会按每日上限提醒。这是通用饮食参考，不替代医生，不调整药物。": "After you select chronic condition tags, meal logging, recipe creation, and pre-meal checks will remind you of daily limits. This is general dietary information, not a substitute for a doctor, and does not change medication.",
    "正在读取你的规则…": "Loading your rules…",
    "我的慢病标签": "My chronic tags",
    "选择适用的情况（可多选）": "Choose what applies (multiple allowed)",
    "保存慢病标签": "Save chronic tags",
    "每日上限": "Daily limits",
    "你的参考上限": "Your reference limits",
    "上限为通用参考，会随你的档案与标签变化；嘌呤和部分风险值是估算。": "Limits are general references and vary with your profile and tags; purine and some risk values are estimates.",
    "怎么吃": "How to eat",
    "进餐顺序与原则": "Meal order and principles",
    "食材红黑榜": "Food red and black lists",
    "红榜优先，黑榜少碰": "Prefer red-list foods, limit black-list foods",
    "按每 100g 的本地估计值筛选常见食材；红黑榜不是“能吃 / 不能吃”的绝对清单，仍要结合份量、做法和医嘱。": "Common foods are screened using local estimates per 100 g. Red and black lists are not absolute “can eat / cannot eat” rules; consider portions, preparation, and medical advice.",
    "最近 7 天": "Last 7 days",
    "周度风险复盘": "Weekly risk review",
    "表格较宽时，可左右滑动查看；键盘聚焦表格区域后可用方向键横向滚动。": "When the table is wider than the screen, swipe left or right. With keyboard focus on the table region, use the arrow keys to scroll.",
    "FridgeChef · 通用饮食提醒，不替代医生": "FridgeChef · General dietary reminders, not a substitute for a doctor",
    "红榜（相对更适合的常见食材）": "Red list (common foods that are relatively better choices)",
    "黑榜（需限制的常见食材）": "Black list (common foods to limit)",
    "{label} · 红黑榜": "{label} · red and black lists",
    "多病共存提示": "Multiple-condition notice",
    "你勾选了多个慢病标签：任一标签需限制的食材已从所有红榜中移除，不会同时出现在红榜和黑榜。": "You selected multiple chronic condition tags: any food limited by one tag has been removed from every red list, so no food appears on both lists.",
    "冲突食材：{items}": "Conflicting foods: {items}",
    "暂无说明": "No explanation available",
    "种": "types",
    "低": "Low",
    "中": "Medium",
    "高": "High",
    "添加糖超限": "Days over added-sugar limit",
    "钠超限": "Days over sodium limit",
    "嘌呤超限": "Days over purine limit",
    "脂肪超限": "Days over fat limit",
    "{days} 天": "{days} days",
    "日期": "Date",
    "餐数": "Meals",
    "添加糖 g": "Added sugar (g)",
    "嘌呤 mg（估算）": "Purine mg (estimated)",
    "超限项": "Exceeded limits",
    "单餐风险提示": "Per-meal risk flags",
    "添加糖": "Added sugar",
    "钠": "Sodium",
    "嘌呤": "Purine",
    "脂肪": "Fat",
    "最近 7 天还没有饮食记录，无法复盘。": "No meal records in the last 7 days, so there is nothing to review.",
    "加载失败，请稍后再试。": "Loading failed. Please try again later.",
    "正在保存…": "Saving…",
    "慢病标签已保存。": "Chronic tags saved.",
    "当前标签没有额外数值上限，按通用饮食原则即可。": "These tags have no extra numeric limits; follow general dietary principles.",
    "先勾选慢病标签并保存，才会出现对应的每日上限。": "Select and save chronic tags to see the matching daily limits.",
    "先在档案里选择慢病标签，再查看红黑榜。": "Select chronic tags in your profile to see the red and black lists.",
    "2型糖尿病": "Type 2 diabetes",
    "高血压": "Hypertension",
    "痛风": "Gout",
    "高血脂": "Hyperlipidemia",
    "控糖：优先低 GI、少添加糖，主食粗细搭配，注意总量。": "Blood sugar: favor low GI and less added sugar, mix whole grains with staples, and watch portions.",
    "控盐：少咸菜、加工肉和高盐调味，多用蒸煮凉拌。": "Salt: limit pickles, processed meat, and salty seasonings; favor steaming, boiling, and cold dishes.",
    "控嘌呤：少动物内脏、浓汤和部分海鲜，保证饮水。": "Purines: limit organ meats, rich broths, and some seafood; stay hydrated.",
    "控脂：少油炸和肥肉，脂肪供能不超过全天的约 30%。": "Fat: limit fried food and fatty meat; keep fat at about 30% or less of daily energy.",
    "以上为通用饮食提醒，不构成医疗诊断或治疗方案；慢病、孕期、术后、用药或过敏体质请遵医嘱或咨询注册营养师。": "The above are general dietary reminders, not medical diagnosis or treatment. If you have a chronic condition, are pregnant, recovering from surgery, taking medication, or have allergies, follow medical advice or consult a registered dietitian.",
    "钠上限": "Sodium limit",
    "添加糖上限": "Added-sugar limit",
    "嘌呤上限（估算）": "Purine limit (estimated)",
    "脂肪参考上限": "Fat reference limit",
    "高 GI 警戒线": "High-GI threshold",
    "（GI ≥ 此值提醒）": "(remind when GI is at or above this value)",
    "mg/天": "mg/day",
    "g/天": "g/day",
    "：": ": ",
    "、": ", ",
    "；": "; ",

    "月报": "Monthly report",
    "自然月日均统计": "Calendar-month daily averages",
    "选择月份": "Choose month",
    "查看月报": "View monthly report",
    "格式 YYYY-MM，例如 2026-12；不能晚于当前月，输入后按 Enter 也可查看。": "Use YYYY-MM, for example 2026-12. It cannot be later than the current month. Press Enter to view it.",
    "正在读取本月统计…": "Loading this month’s statistics…",
    "月份格式应为 YYYY-MM，例如 2026-12。": "Use the month format YYYY-MM, for example 2026-12.",
    "不能查询未来月份，请选择不晚于当前月的月份。": "Future months are not available. Choose a month no later than the current month.",
    "当前仍显示 {month} 的月报。": "Still showing the {month} monthly report.",
    "正在读取 {month} 月报…": "Loading the {month} monthly report…",
    "当前显示 {month} 的月报。": "Showing the {month} monthly report.",
    "已更新 {month} 的月报。": "Updated the {month} monthly report.",
    "读取失败，请稍后再试。": "Loading failed. Please try again later.",
    "月报读取失败。": "Could not load the monthly report.",
    "有记录的天数 / 已过天数": "Days recorded / days elapsed",
    "日均热量 kcal": "Daily average calories (kcal)",
    "日均蛋白质 g": "Daily average protein (g)",
    "日均碳水 g": "Daily average carbs (g)",
    "日均脂肪 g": "Daily average fat (g)",
    "日均纤维 g": "Daily average fiber (g)",
    "这个月记录 {recorded} 天，日均值只按有记录的天数平均；数值均为估算。": "You recorded {recorded} days this month. Daily averages include only recorded days; all values are estimates.",
    "这个月只记录了 {recorded} 天（少于 3 天），数据不足，日均值只代表已记录的日子。": "You recorded only {recorded} days this month (fewer than 3). Data is limited; daily averages describe recorded days only.",
    "还没有设置慢病标签；可以在「慢病规则」里勾选后查看周度风险复盘。": "No chronic tags are set yet. Select them in Chronic condition rules to see the weekly risk review.",
    "添加糖超限 {days} 天": "Added sugar over limit: {days} days",
    "钠超限 {days} 天": "Sodium over limit: {days} days",
    "嘌呤超限 {days} 天": "Purine over limit: {days} days",
    "脂肪超限 {days} 天": "Fat over limit: {days} days",
    "最近 7 天慢病风险复盘：{parts}。详见「慢病规则」页。": "Chronic-condition risk review for the last 7 days: {parts}. See Chronic condition rules for details.",
    "没有超限记录": "no limits exceeded",

    "不吃某样？换成别的": "Can’t eat an ingredient? Swap it",
    "从同类、热量接近的食材里挑替代，按克数重算每份营养；只做估算，仍需确认过敏原与忌口。": "Choose a replacement from a similar food group with close calories; nutrition per serving is recalculated by weight. These are estimates; still check allergens and dietary restrictions.",
    "要替换的食材": "Ingredient to replace",
    "替代食材（可空，自动从同类里选）": "Replacement ingredient (optional; chosen automatically from a similar group)",
    "例如：菜花": "e.g. cauliflower",
    "预览替换": "Preview replacement",
    "保存为我的新菜谱": "Save as my new recipe",
    "先选一个要替换的食材。": "Choose an ingredient to replace first.",
    "输入已变化，请重新预览。": "The input changed. Preview again before saving.",
    "正在保存新菜谱…": "Saving your new recipe…",
    "正在按营养接近度找替代…": "Finding a nutritionally similar replacement…",
    "已保存为我的新菜谱（编号 {id}）。": "Saved as your new recipe (ID {id}).",
    "打开新菜谱": "Open new recipe",
    "预览完成；确认后可保存为新的自定义菜谱，不会改原菜谱。": "Preview ready. Save it as a new custom recipe if it looks right; the original recipe will not change.",
    "替换失败，请稍后再试。": "Replacement failed. Please try again later.",
    "{replaced} → {replacement}：{before} g 换成 {after} g；每份热量 {old_cal} → {new_cal} kcal（变化 {pct}%），蛋白质 {old_protein} → {new_protein} g，碳水 {old_carbs} → {new_carbs} g，脂肪 {old_fat} → {new_fat} g。": "{replaced} → {replacement}: {before} g replaced with {after} g; calories per serving {old_cal} → {new_cal} kcal (change {pct}%), protein {old_protein} → {new_protein} g, carbs {old_carbs} → {new_carbs} g, fat {old_fat} → {new_fat} g.",
    "热量波动在 5% 以内。": "Calorie change is within 5%.",
    "热量波动超过 5%，请留意份量。": "Calorie change exceeds 5%; watch the portion.",

    "休息日 / 基础": "Rest day / base",
    "训练日（含练后加餐）": "Training day (with post-workout snack)",
    "训练日 / 休息日仅健身方向可选；当前方向按普通日目标显示。": "Training day and rest day are available only in Fitness direction; the current direction uses normal-day targets.",
    "正在更新今日数据…": "Updating today’s data…",
    "已保留上一次的数据。": "Kept the previous data.",
    "更细的今日数据加载失败。": "Could not load today’s detailed data.",
    "碳水 g（已摄入 / 目标）": "Carbs (g, consumed / target)",
    "脂肪 g（已摄入 / 目标）": "Fat (g, consumed / target)",
    "膳食纤维 g（已摄入 / 目标）": "Fiber (g, consumed / target)",
    "运动消耗 kcal": "Exercise burn (kcal)",
    "含运动的蛋白质额度 g": "Protein allowance with exercise (g)",
    "{value}（无目标）": "{value} (no target)",
    "今天没有慢病上限提醒。": "No chronic-condition limit warnings today.",
    "今日均衡度：{score} 分。{message}": "Today’s balance score: {score}. {message}",
    "当前按「训练日」标准显示。": "Showing targets for “Training day”.",
    "当前按「{label}」标准显示。": "Showing targets for “{label}”.",
    "当前按基础目标显示。": "Showing base targets.",
    "删除": "Delete",
    "取消": "Cancel",
    "确认删除": "Confirm delete",
    "删除{name}的运动记录": "Delete workout record: {name}",
    "确认删除{name}的运动记录": "Confirm deleting workout record: {name}",
    "再次点击“确认删除”将永久移除这条运动记录；点“取消”可保留。": "Click “Confirm delete” again to permanently remove this workout record; click “Cancel” to keep it.",
    "已取消删除。": "Deletion cancelled.",
    "删除中…": "Deleting…",
    "正在删除这条运动记录…": "Deleting this workout record…",
    "已删除这条运动记录。": "Workout record deleted.",
    "删除失败。": "Delete failed.",
    "今天还没有运动消耗记录。": "No exercise burn records today.",
    "今日运动合计 {calories} kcal，蛋白质额度约 +{protein} g。": "Exercise burn today: {calories} kcal; protein allowance about +{protein} g.",
    "运动记录加载失败。": "Could not load workout records.",
    "请填写运动名称。": "Enter an exercise name.",
    "请填写时长，或者直接填消耗千卡。": "Enter duration or calories burned.",
    "正在记录…": "Recording…",
    "已记录：{name} {calories} kcal；今日热量与蛋白质额度已上调（估算）。": "Recorded: {name}, {calories} kcal. Today’s calorie and protein allowances were increased (estimated).",
    "记录失败，请稍后再试。": "Could not record this. Please try again later.",
    "{name} · {minutes} 分钟 · {calories} kcal（{intensity}）": "{name} · {minutes} min · {calories} kcal ({intensity})",
    "{slot}：{title}{servings}，{calories} kcal / 蛋白 {protein} g": "{slot}: {title}{servings}, {calories} kcal / protein {protein} g",
    " 份": " servings",
    "碳水 {value} g": "carbs {value} g",
    "。理由：{reason}": ". Reason: {reason}",
    "慢病提醒：{flags}": "Chronic-condition warning: {flags}",
    "{date} · {dayType} · 合计 {calories} kcal / 蛋白 {protein} g": "{date} · {dayType} · total {calories} kcal / protein {protein} g",
    "{label} · 合计 {calories} kcal / 蛋白 {protein} g": "{label} · total {calories} kcal / protein {protein} g",
    "餐单": "Meal plan",
    "训练日": "Training day",
    "休息日": "Rest day",
    "普通日": "Normal day",
    "正在更新餐单…": "Updating meal plan…",
    "已生成 7 天参考食谱。": "Generated a 7-day reference meal plan.",
    "已生成{day}。营养为估算，请按实际情况确认。": "Generated {day}. Nutrition is estimated; confirm against your actual meal.",
    "暂时无法生成餐单，请先完善身体档案。": "Could not generate a meal plan. Complete your body profile first.",
    "已保留上一次生成的餐单。": "Kept the previously generated meal plan.",
    "餐单提醒": "Meal-plan note",
    "糖尿病餐单：每餐估算 GL 控制在 40 以内（份量护栏）；单餐 GL ≥ 20 会显示教育性提醒（常见高 GL 分级，不是临床上限）。「达标」仅指热量与宏量目标。": "Diabetes meal plan: each meal’s estimated GL is kept at or below 40 as a portion guardrail; meals with estimated GL ≥ 20 show an educational reminder (the common high-GL grading, not a clinical limit). “Target achieved” refers to energy and macronutrient targets only.",
  });
  Object.assign(ES, {
    "餐单提醒": "Aviso del plan de comidas",
    "糖尿病餐单：每餐估算 GL 控制在 40 以内（份量护栏）；单餐 GL ≥ 20 会显示教育性提醒（常见高 GL 分级，不是临床上限）。「达标」仅指热量与宏量目标。": "Plan de comidas para diabetes: la carga glucémica (GL) estimada de cada comida se mantiene en 40 o menos como límite de ración; las comidas con GL estimada ≥ 20 muestran un aviso educativo (la clasificación habitual de GL alta, no un límite clínico). «Objetivo alcanzado» solo se refiere a las calorías y los macronutrientes.",
  });

  Object.assign(ES, {"只做健康信息参考，不诊断、不开药、不能替代医生。要改模式，去聊天里说「医疗健康」或「选择健身目标」。": "Solo es información general de salud; no ofrece diagnósticos ni recetas y no sustituye la consulta de un médico. Para cambiar el modo, di «Salud médica» o «Elegir objetivos de fitness» en el chat.", "我的数据": "Mis datos", "导出你的档案、记录与聊天，或永久删除账号及其个人数据。删除后无法恢复。": "Exporta tu perfil, registros y chats, o elimina permanentemente tu cuenta y tus datos personales. La eliminación no se puede deshacer.", "导出我的数据": "Exportar mis datos", "删除账号": "Eliminar cuenta", "请先登录后再导出。": "Inicia sesión antes de exportar.", "正在准备导出文件…": "Preparando tu exportación…", "导出失败，请稍后再试。": "Error en la exportación. Inténtalo de nuevo más tarde.", "数据已导出；文件仅保存在你的设备上。": "Tus datos se han exportado; el archivo se guarda únicamente en tu dispositivo.", "请先登录后再删除账号。": "Inicia sesión antes de eliminar tu cuenta.", "删除账号会永久清除你的档案、记录和聊天，无法恢复。请输入当前密码确认：": "Al eliminar tu cuenta se eliminan permanentemente tu perfil, registros y chats. Esta acción no se puede deshacer. Introduce tu contraseña actual para confirmar:", "未输入密码，账号未删除。": "No se introdujo ninguna contraseña. Tu cuenta no se ha eliminado.", "最后一次确认：确定永久删除账号吗？": "Confirmación final: ¿eliminar tu cuenta de forma permanente?", "正在删除账号…": "Eliminando tu cuenta…", "删除失败，请稍后再试。": "Error en la eliminación. Inténtalo de nuevo más tarde.", "账号已删除。即将返回登录页。": "Tu cuenta se ha eliminado. Volviendo a la página de inicio de sesión.", "跳到主要内容": "Saltar al contenido principal", "常用工具导航": "Navegación de herramientas rápidas", "识图与录入": "Reconocimiento y registro por foto", "慢病规则": "Reglas de condiciones crónicas", "周报": "Informe semanal", "我的冰箱": "Mi nevera", "购物清单": "Lista de compras", "制定菜谱": "Crear una receta", "我的菜谱": "Mis recetas", "我的收藏": "Mis favoritos", "更细一点的今日记录": "Un vistazo detallado al día de hoy", "营养素、均衡度、慢病提醒与运动消耗": "Nutrientes, equilibrio, recordatorios de condiciones crónicas y quema calórica por ejercicio", "摄入标准：": "Estándar de ingesta:", "运动名称": "Nombre del ejercicio", "例如：快走": "p. ej., caminata rápida", "时长（分钟）": "Duración (minutos)", "强度": "Intensidad", "消耗千卡（可空，自动估算）": "Calorías quemadas (opcional, estimación automática)", "记下这次运动": "Registrar este entrenamiento", "营养下限和慢病提醒是通用参考；不构成医学建议，也不替代医生或营养师。": "Los valores mínimos de ingesta nutricional y los recordatorios de condiciones crónicas son referencias generales, no constituyen consejo médico y no sustituyen a un médico ni a un dietista.", "按目标搭配": "Adaptado a tus objetivos", "今天 / 这周的餐单": "Plan de comidas para hoy / esta semana", "按你的目标、口味、收藏与慢病标签选菜；训练日参考热量 +150 kcal、碳水占比提高，并安排练后加餐。只为估算参考。": "Las comidas se seleccionan a partir de tus objetivos, gustos, favoritos y etiquetas de condiciones crónicas. Los objetivos para días de entrenamiento añaden 150 kcal, aumentan la proporción de carbohidratos e incluyen un tentempié post-entrenamiento. Son solo estimaciones.", "休息日单日餐单": "Plan diario de comidas para días de descanso", "训练日单日餐单": "Plan de comidas para un día de entrenamiento", "一周 7 天食谱": "Plan de comidas semanal de 7 días", "拍照识别与录入 · FridgeChef": "Reconocimiento de fotos y registro · FridgeChef", "拍照识别与录入": "Reconocimiento de fotos y registro", "拍下来，交给小胜": "Toma una foto y deja que Xiaosheng te ayude", "营养标签、食材新鲜度、餐盘照片与 10 秒内的用餐短视频都可以在这里识别。识别结果是估算，保存前可核对并修改；疑似变质的食材不要食用。": "Aquí se pueden reconocer etiquetas nutricionales, la frescura de los ingredientes, fotos de platos y videos de comidas de hasta 10 segundos. Los resultados son estimaciones; revísalos y edítalos antes de guardarlos. No consumas alimentos que puedan estar en mal estado.", "我已知悉并同意：上传的照片或视频会发送至第三方视觉模型处理。": "Entiendo y acepto: las fotos o los videos subidos se enviarán a un modelo de visión de terceros para su procesamiento.", "未勾选时，下方四类识别按钮都不会发送请求；识别结果保存前可核对/修改。": "Mientras no marques esta casilla, ninguno de los cuatro botones de reconocimiento enviará una solicitud. Podrás revisar y editar los resultados antes de guardarlos.", "营养标签 OCR": "OCR de etiquetas nutricionales", "预包装食品营养表": "Etiqueta nutricional de alimento envasado", "拍营养成分表，按每 100g 解析，再按你实际吃的克数折算。缺失的营养素会用菜名估算补齐；识别后可核对/修改菜名、餐次、份量及营养值再保存。": "Fotografía la etiqueta nutricional; los valores se extraen por cada 100 g y se ajustan a la cantidad que consumiste. Los nutrientes que falten se completan a partir del nombre del plato. Tras el reconocimiento, podrás revisar o editar el nombre del plato, la comida, la porción y los nutrientes antes de guardar.", "营养成分表照片（JPG / PNG / WebP）": "Foto de la etiqueta nutricional (JPG / PNG / WebP)", "食用量（克）": "Cantidad de porción (g)", "餐次": "Comida", "加餐": "Merienda", "早餐": "Desayuno", "午餐": "Almuerzo", "晚餐": "Cena", "食品名称（可空，识别不出时自己填）": "Nombre del alimento (opcional; introdúcelo si el reconocimiento no puede leerlo)", "识别营养表": "Reconocer etiqueta nutricional", "保存前核对/修改": "Revisar / editar antes de guardar", "菜名": "Nombre del plato", "本次份量（克）": "Esta porción (g)", "本次热量（kcal）": "Calorías de esta porción (kcal)", "蛋白质（g）": "Proteína (g)", "碳水（g）": "Carbohidratos (g)", "脂肪（g）": "Grasas (g)", "钠（mg）": "Sodio (mg)", "添加糖（g）": "Azúcares añadidos (g)", "确认并记入饮食记录": "Confirmar y añadir al registro de comidas", "食材新鲜度": "Frescura de los ingredientes", "看看食材还新不新鲜": "Consulta el estado de frescura de un ingrediente", "只根据照片外观给出分级、食用与保存建议和大致剩余天数；不能替代闻气味、摸质地和核对保质期。识别后可核对/修改名称、数量、单位和是否加入冰箱。": "La calificación, las recomendaciones de consumo, los consejos de almacenamiento y los días restantes aproximados se basan únicamente en la apariencia; huele, toca y comprueba siempre la fecha de caducidad. Tras el reconocimiento, podrás revisar o editar el nombre, la cantidad, la unidad y si quieres añadirlo a la nevera.", "食材照片（蔬菜 / 肉类）": "Foto del ingrediente (verduras / carne)", "数量": "Cantidad", "单位": "Unidad", "识别新鲜度": "Comprobar frescura", "保存名称": "Nombre para guardar", "保存数量": "Cantidad para guardar", "保存单位": "Unidad para guardar", "加入我的冰箱": "Añadir a mi nevera", "一键加入我的冰箱": "Añadir a mi nevera", "短视频整餐": "Comida a partir de un vídeo corto", "10 秒内的用餐视频": "Vídeo de comida de hasta 10 segundos", "最多抽 5 个关键帧并去重，再识别整餐；同名菜品取平均，不同菜品求和。需要本机有 ffmpeg。识别后可核对/修改菜名、餐次、份量和四项宏量营养再保存。": "Se extraen hasta cinco fotogramas clave y se eliminan los duplicados; a continuación, se reconoce toda la comida. Los platos repetidos se promedian y los distintos platos se suman. Se requiere ffmpeg en este equipo. Después del reconocimiento, puedes revisar o editar el nombre del plato, la comida, las raciones y los cuatro macronutrientes antes de guardar.", "用餐短视频（MP4 / WebM / MOV，≤10 秒，≤40MB）": "Vídeo de comida (MP4 / WebM / MOV, hasta 10 s y 40 MB)", "识别整餐": "Reconocer toda la comida", "份量（份）": "Raciones", "总热量（kcal）": "Calorías totales (kcal)", "保存为这一餐": "Guardar como esta comida", "餐盘照片记一餐": "Registrar comida desde una foto del plato", "拍一张，先估算再入账": "Toma una foto, estima primero y luego registra", "识别菜名、份量与营养，营养值为 AI 粗估（误差未校准，仅供参考）；保存前请核对/修改菜名、餐次、份量和营养值。": "Se reconocen el nombre del plato, la porción y los nutrientes. Los valores nutricionales son estimaciones de IA sin calibrar (solo como referencia); revisa o edita el nombre del plato, la comida, las raciones y los nutrientes antes de guardar.", "餐盘照片（JPG / PNG / WebP，≤10MB）": "Foto del plato (JPG / PNG / WebP, hasta 10 MB)", "识别并估算": "Reconocer y estimar", "热量（kcal）": "Calorías (kcal)", "保存到饮食记录": "Guardar en el registro de comidas", "营养数字为估算，仅供参考，不构成医疗建议；新鲜度识别不保证食品安全。": "Las cifras nutricionales son estimaciones solo de referencia y no constituyen asesoramiento médico. El reconocimiento de frescura no garantiza la seguridad alimentaria.", "FridgeChef · 先识别，再确认": "FridgeChef · Reconocer primero, confirmar después", "操作没有成功，请稍后再试。": "Se ha producido un error. Inténtalo más tarde.", "网络开小差了，请稍后再试。": "Red no disponible. Inténtalo más tarde.", "请先登录。": "Inicia sesión primero.", "饮食提醒": "Recordatorio dietético", "请先勾选同意：上传的照片或视频会发送至第三方视觉模型处理。": "Marca primero la casilla de consentimiento: las fotos o vídeos subidos se envían a un modelo de visión de terceros.", "请填写“{field}”。": "Rellena «{field}».", "“{field}”不能超过 {max} 个字符。": "«{field}» no puede superar los {max} caracteres.", "请检查“{field}”：需要填写有效数值。": "Revisa «{field}»: introduce un número válido.", "请先选择一张营养成分表照片。": "Elige primero una foto de la etiqueta nutricional.", "正在识别营养成分表…": "Reconociendo la etiqueta nutricional…", "没看清营养标签，请重拍或手动输入。": "No se pudo leer la etiqueta. Vuelve a tomar la foto o introdúcela manualmente.", "没能看清营养成分表，请把标签拍正、拍全并保证光线充足，或手动输入。": "No se pudo leer con claridad la etiqueta nutricional. Mantén la etiqueta en posición vertical, completamente encuadrada y bien iluminada, o introdúcela manualmente.", "{food} · 本次 {grams} 克": "{food} · {grams} g en esta ración", "每 100g 热量 kcal": "Calorías por 100 g (kcal)", "每 100g 蛋白质 g": "Proteína por 100 g (g)", "每 100g 碳水 g": "Carbohidratos por 100 g (g)", "每 100g 脂肪 g": "Grasa por 100 g (g)", "本次热量 kcal": "Calorías de esta ración (kcal)", "本次蛋白质 g": "Proteína de esta ración (g)", "本次碳水 g": "Carbohidratos de esta ración (g)", "本次脂肪 g": "Grasa de esta ración (g)", "本次钠 mg": "Sodio de esta porción (mg)", "本次添加糖 g": "Azúcares añadidos de esta porción (g)", "识别完成；保存前可核对/修改菜名、份量、餐次和营养值。": "Reconocimiento completado. Revisa o edita el nombre del plato, la porción, la comida y los nutrientes antes de guardar.", "识别失败，请稍后再试。": "Error en el reconocimiento. Inténtalo de nuevo más tarde.", "已记入{meal}：{dish}。": "Registrado en {meal}: {dish}.", "已保存": "Guardado", "保存失败，请稍后再试。": "Error al guardar. Inténtalo de nuevo más tarde.", "已勾选加入我的冰箱，可继续核对后保存。": "La opción «Añadir a la nevera» está marcada. Revisa y guarda cuando estés listo.", "已取消“加入我的冰箱”；重新勾选后可保存。": "Retirado de la nevera. Vuelve a marcarlo para guardar.", "请先选择一张食材照片。": "Primero elige una foto del ingrediente.", "正在看食材的新鲜度…": "Comprobando la frescura del ingrediente…", "没看清食材，请重拍或手动判断。": "No se pudo ver el ingrediente con claridad. Vuelve a tomar la foto o evalúalo manualmente.", "没看清食材，请重拍或手动判断；AI 新鲜度仅供参考。": "No se pudo ver el ingrediente con claridad. Vuelve a tomar la foto o evalúalo manualmente. Los resultados de frescura de la IA son solo de referencia.", "外观看起来可食用（仍需自行确认）": "Parece comestible en la foto (compruébalo tú mismo)", "不建议食用": "No comer", "天": "días", "新鲜度": "Frescura", "评分": "Puntuación", "食用建议": "Consejo de consumo", "可保存天数": "Tiempo de conservación estimado", "可信度": "Confianza", "保存建议：": "Consejo de almacenamiento: ", "识别完成；保存前可核对/修改名称、数量和单位。": "Reconocimiento completado. Revisa o edita el nombre, la cantidad y la unidad antes de guardar.", "请先勾选“加入我的冰箱”，或取消本次保存。": "Marca primero «Añadir a mi nevera» o cancela este guardado.", "已加入「我的冰箱」：{name}（{quantity} {unit}）。": "Añadido a Mi nevera: {name} ({quantity} {unit}).", "已加入冰箱": "Añadido a la nevera", "加入冰箱失败，请稍后再试。": "No se pudo añadir a la nevera. Inténtalo de nuevo más tarde.", "新鲜": "Fresco", "略有放置": "Ligeramente pasado", "不太新鲜": "Poco fresco", "疑似变质": "Posiblemente estropeado", "无法确定": "Incierto", "份": "porciones", "请先选择一个 10 秒以内的用餐短视频。": "Elige primero un vídeo de comida de 10 segundos o menos.", "正在抽帧并识别整餐，可能需要十几秒…": "Extrayendo fotogramas y reconociendo la comida; esto puede tardar unos segundos…", "没从视频里认出食物，请重拍或手动记一餐。": "No se reconoció ningún alimento en el vídeo. Vuelve a grabar o registra la comida manualmente.", "识别到 {count} 样（共抽 {frames} 个去重关键帧）": "Se reconocieron {count} elementos ({frames} fotogramas clave únicos)", "总热量 kcal": "Calorías totales (kcal)", "蛋白质 g": "Proteína (g)", "碳水 g": "Carbohidratos (g)", "脂肪 g": "Grasas (g)", "{dish}：{calories} kcal / 蛋白 {protein} g（{frames} 帧）": "{dish}: {calories} kcal / proteína {protein} g ({frames} fotogramas)", "识别完成；保存前可核对/修改菜名、餐次、份量和营养值。": "Reconocimiento completado. Revisa o edita el nombre del plato, la comida, las raciones y los nutrientes antes de guardar.", "视频识别失败，请稍后再试。": "Error en el reconocimiento de video. Inténtalo de nuevo más tarde.", "请先选择一张餐盘照片。": "Primero elige una foto del plato.", "正在识别和估算…": "Reconociendo y calculando…", "没认出食物，请重拍或手动输入。": "No se reconoció ningún alimento. Vuelve a tomar la foto o introdúcelo manualmente.", "没认出食物，请重拍或手动输入": "No se reconoció ningún alimento. Vuelve a tomar la foto o introdúcelo manualmente.", "热量 kcal": "Calorías (kcal)", "纤维 g": "Fibra (g)", "钠 mg": "Sodio (mg)", "GI 估算": "IG estimado", "视频整餐": "Comida en video", "慢病饮食规则 · FridgeChef": "Reglas dietéticas crónicas · FridgeChef", "慢病饮食规则": "Reglas dietéticas crónicas", "把你的忌口，变成每餐的提醒": "Convierte tus restricciones dietéticas en recordatorios para cada comida", "勾选你的慢病标签后，记录饮食、制定食谱和餐前校验都会按每日上限提醒。这是通用饮食参考，不替代医生，不调整药物。": "Después de seleccionar etiquetas de enfermedades crónicas, el registro de comidas, la creación de recetas y las comprobaciones previas a las comidas te recordarán los límites diarios. Es información dietética general, no sustituye a un médico y no modifica la medicación.", "正在读取你的规则…": "Cargando tus reglas…", "我的慢病标签": "Mis etiquetas de enfermedades crónicas", "选择适用的情况（可多选）": "Elige las que correspondan (se permiten varias)", "保存慢病标签": "Guardar etiquetas de enfermedades crónicas", "每日上限": "Límites diarios", "你的参考上限": "Tus límites de referencia", "上限为通用参考，会随你的档案与标签变化；嘌呤和部分风险值是估算。": "Los límites son referencias generales y varían según tu perfil y etiquetas; la purina y algunos valores de riesgo son estimaciones.", "怎么吃": "Cómo comer", "进餐顺序与原则": "Orden y principios de las comidas", "食材红黑榜": "Listas roja y negra de alimentos", "红榜优先，黑榜少碰": "Prefiere los alimentos de la lista roja y limita los de la lista negra", "按每 100g 的本地估计值筛选常见食材；红黑榜不是“能吃 / 不能吃”的绝对清单，仍要结合份量、做法和医嘱。": "Los alimentos comunes se evalúan con estimaciones locales por cada 100 g. Las listas roja y negra no son reglas absolutas de “puede comer / no puede comer”; considera las porciones, la preparación y el consejo médico.", "最近 7 天": "Últimos 7 días", "周度风险复盘": "Revisión semanal de riesgo", "表格较宽时，可左右滑动查看；键盘聚焦表格区域后可用方向键横向滚动。": "Cuando la tabla sea más ancha que la pantalla, desliza hacia la izquierda o la derecha. Con el foco del teclado en el área de la tabla, usa las flechas para desplazarte.", "FridgeChef · 通用饮食提醒，不替代医生": "FridgeChef · Recordatorios dietéticos generales, no sustituyen a un médico", "红榜（相对更适合的常见食材）": "Lista roja (alimentos comunes que son opciones relativamente mejores)", "黑榜（需限制的常见食材）": "Lista negra (alimentos comunes que debes limitar)", "{label} · 红黑榜": "{label} · listas roja y negra", "多病共存提示": "Aviso de múltiples enfermedades", "你勾选了多个慢病标签：任一标签需限制的食材已从所有红榜中移除，不会同时出现在红榜和黑榜。": "Seleccionaste varias etiquetas de enfermedades crónicas: cualquier alimento limitado por una etiqueta se ha eliminado de todas las listas rojas, por lo que ningún alimento aparece en ambas listas.", "冲突食材：{items}": "Alimentos en conflicto: {items}", "暂无说明": "No hay explicación disponible", "种": "Tipos", "低": "Bajo", "中": "Medio", "高": "Alto", "添加糖超限": "Días por encima del límite de azúcar añadido", "钠超限": "Días por encima del límite de sodio", "嘌呤超限": "Días por encima del límite de purinas", "脂肪超限": "Días por encima del límite de grasas", "{days} 天": "{days} días", "日期": "Fecha", "餐数": "Comidas", "添加糖 g": "Azúcar añadido (g)", "嘌呤 mg（估算）": "Purinas (mg) (estimado)", "超限项": "Límites excedidos", "单餐风险提示": "Alertas de riesgo por comida", "添加糖": "Azúcar añadido", "钠": "Sodio", "嘌呤": "Purinas", "脂肪": "Grasas", "最近 7 天还没有饮食记录，无法复盘。": "No hay registros de comidas de los últimos 7 días, por lo que no hay nada que revisar.", "加载失败，请稍后再试。": "Error al cargar. Inténtalo de nuevo más tarde.", "正在保存…": "Guardando…", "慢病标签已保存。": "Etiquetas de condiciones crónicas guardadas.", "当前标签没有额外数值上限，按通用饮食原则即可。": "Estas etiquetas no tienen límites numéricos adicionales; sigue los principios generales de alimentación.", "先勾选慢病标签并保存，才会出现对应的每日上限。": "Selecciona y guarda etiquetas de condiciones crónicas para ver los límites diarios correspondientes.", "先在档案里选择慢病标签，再查看红黑榜。": "Selecciona etiquetas de condiciones crónicas en tu perfil para ver las listas roja y negra.", "2型糖尿病": "Diabetes tipo 2", "高血压": "Hipertensión", "痛风": "Gota", "高血脂": "Hiperlipidemia", "控糖：优先低 GI、少添加糖，主食粗细搭配，注意总量。": "Azúcar en sangre: prefiere alimentos de IG bajo y menos azúcar añadido, combina cereales integrales con alimentos básicos y controla las porciones.", "控盐：少咸菜、加工肉和高盐调味，多用蒸煮凉拌。": "Sal: limita los encurtidos, las carnes procesadas y los condimentos salados; prefiere los platos al vapor, hervidos y fríos.", "控嘌呤：少动物内脏、浓汤和部分海鲜，保证饮水。": "Purinas: limita las vísceras, los caldos concentrados y algunos mariscos; mantente hidratado.", "控脂：少油炸和肥肉，脂肪供能不超过全天的约 30%。": "Grasas: limita los fritos y las carnes grasas; mantén las grasas en torno al 30 % o menos de la energía diaria.", "以上为通用饮食提醒，不构成医疗诊断或治疗方案；慢病、孕期、术后、用药或过敏体质请遵医嘱或咨询注册营养师。": "Lo anterior son recordatorios generales de alimentación, no un diagnóstico ni tratamiento médico. Si tienes una condición crónica, estás embarazada, te recuperas de una cirugía, tomas medicamentos o tienes alergias, sigue las indicaciones médicas o consulta a un dietista titulado.", "钠上限": "Límite de sodio", "添加糖上限": "Límite de azúcar añadido", "嘌呤上限（估算）": "Límite de purinas (estimado)", "脂肪参考上限": "Límite de referencia de grasas", "高 GI 警戒线": "Umbral de IG alto", "（GI ≥ 此值提醒）": "(avisar cuando el IG sea igual o superior a este valor)", "mg/天": "mg/día", "g/天": "g/día", "：": ": ", "、": ", ", "；": "; ", "月报": "Informe mensual", "自然月日均统计": "Promedios diarios del mes calendario", "选择月份": "Elegir mes", "查看月报": "Ver informe mensual", "格式 YYYY-MM，例如 2026-12；不能晚于当前月，输入后按 Enter 也可查看。": "Use el formato AAAA-MM, por ejemplo 2026-12. No puede ser posterior al mes actual. Pulse Intro para verlo.", "正在读取本月统计…": "Cargando las estadísticas de este mes…", "月份格式应为 YYYY-MM，例如 2026-12。": "Use el formato de mes AAAA-MM, por ejemplo 2026-12.", "不能查询未来月份，请选择不晚于当前月的月份。": "Los meses futuros no están disponibles. Elija un mes no posterior al actual.", "当前仍显示 {month} 的月报。": "Sigue mostrándose el informe mensual de {month}.", "正在读取 {month} 月报…": "Cargando el informe mensual de {month}…", "当前显示 {month} 的月报。": "Mostrando el informe mensual de {month}.", "已更新 {month} 的月报。": "Se actualizó el informe mensual de {month}.", "读取失败，请稍后再试。": "Error de carga. Inténtelo de nuevo más tarde.", "月报读取失败。": "No se pudo cargar el informe mensual.", "有记录的天数 / 已过天数": "Días registrados / días transcurridos", "日均热量 kcal": "Promedio diario de calorías (kcal)", "日均蛋白质 g": "Promedio diario de proteínas (g)", "日均碳水 g": "Promedio diario de carbohidratos (g)", "日均脂肪 g": "Promedio diario de grasas (g)", "日均纤维 g": "Promedio diario de fibra (g)", "这个月记录 {recorded} 天，日均值只按有记录的天数平均；数值均为估算。": "Este mes registró {recorded} días. Los promedios diarios incluyen solo los días registrados; todos los valores son estimaciones.", "这个月只记录了 {recorded} 天（少于 3 天），数据不足，日均值只代表已记录的日子。": "Este mes solo registró {recorded} días (menos de 3). Los datos son limitados; los promedios diarios describen únicamente los días registrados.", "还没有设置慢病标签；可以在「慢病规则」里勾选后查看周度风险复盘。": "Aún no hay etiquetas de enfermedades crónicas configuradas. Selecciónelas en Reglas de enfermedades crónicas para ver la revisión semanal de riesgo.", "添加糖超限 {days} 天": "Azúcar añadido por encima del límite: {days} días", "钠超限 {days} 天": "Sodio por encima del límite: {days} días", "嘌呤超限 {days} 天": "Purinas por encima del límite: {days} días", "脂肪超限 {days} 天": "Grasas por encima del límite: {days} días", "最近 7 天慢病风险复盘：{parts}。详见「慢病规则」页。": "Revisión de riesgo de enfermedades crónicas de los últimos 7 días: {parts}. Consulte Reglas de enfermedades crónicas para más detalles.", "没有超限记录": "sin límites superados", "不吃某样？换成别的": "¿No puede comer un ingrediente? Sustitúyalo", "从同类、热量接近的食材里挑替代，按克数重算每份营养；只做估算，仍需确认过敏原与忌口。": "Elija un sustituto de un grupo de alimentos similar con calorías cercanas; la nutrición por porción se recalcula por peso. Son estimaciones; compruebe también los alérgenos y las restricciones dietéticas.", "要替换的食材": "Ingrediente a sustituir", "替代食材（可空，自动从同类里选）": "Ingrediente sustituto (opcional; se elige automáticamente de un grupo similar)", "例如：菜花": "p. ej., coliflor", "预览替换": "Vista previa del reemplazo", "保存为我的新菜谱": "Guardar como mi nueva receta", "先选一个要替换的食材。": "Elige primero un ingrediente para reemplazar.", "输入已变化，请重新预览。": "La entrada cambió. Vuelve a previsualizar antes de guardar.", "正在保存新菜谱…": "Guardando tu nueva receta…", "正在按营养接近度找替代…": "Buscando un reemplazo nutricionalmente similar…", "已保存为我的新菜谱（编号 {id}）。": "Guardada como tu nueva receta (ID {id}).", "打开新菜谱": "Abrir nueva receta", "预览完成；确认后可保存为新的自定义菜谱，不会改原菜谱。": "Vista previa lista. Guárdala como nueva receta personalizada si te parece bien; la receta original no cambiará.", "替换失败，请稍后再试。": "El reemplazo falló. Inténtalo de nuevo más tarde.", "{replaced} → {replacement}：{before} g 换成 {after} g；每份热量 {old_cal} → {new_cal} kcal（变化 {pct}%），蛋白质 {old_protein} → {new_protein} g，碳水 {old_carbs} → {new_carbs} g，脂肪 {old_fat} → {new_fat} g。": "{replaced} → {replacement}: se reemplazaron {before} g por {after} g; calorías por porción {old_cal} → {new_cal} kcal (cambio {pct}%), proteína {old_protein} → {new_protein} g, carbohidratos {old_carbs} → {new_carbs} g, grasa {old_fat} → {new_fat} g.", "热量波动在 5% 以内。": "El cambio de calorías está dentro del 5%.", "热量波动超过 5%，请留意份量。": "El cambio de calorías supera el 5%; vigila la porción.", "休息日 / 基础": "Día de descanso / base", "训练日（含练后加餐）": "Día de entrenamiento (con snack posentrenamiento)", "训练日 / 休息日仅健身方向可选；当前方向按普通日目标显示。": "El día de entrenamiento y el de descanso solo están disponibles en la dirección Fitness; la dirección actual usa objetivos de día normal.", "正在更新今日数据…": "Actualizando los datos de hoy…", "已保留上一次的数据。": "Se conservaron los datos anteriores.", "更细的今日数据加载失败。": "No se pudieron cargar los datos detallados de hoy.", "碳水 g（已摄入 / 目标）": "Carbohidratos (g, consumidos / objetivo)", "脂肪 g（已摄入 / 目标）": "Grasa (g, consumida / objetivo)", "膳食纤维 g（已摄入 / 目标）": "Fibra (g, consumida / objetivo)", "运动消耗 kcal": "Calorías quemadas con ejercicio (kcal)", "含运动的蛋白质额度 g": "Proteína permitida con ejercicio (g)", "{value}（无目标）": "{value} (sin objetivo)", "今天没有慢病上限提醒。": "Sin advertencias de límite por condiciones crónicas hoy.", "今日均衡度：{score} 分。{message}": "Puntuación de equilibrio de hoy: {score}. {message}", "当前按「训练日」标准显示。": "Mostrando objetivos para “Día de entrenamiento”.", "当前按「{label}」标准显示。": "Mostrando objetivos para “{label}”.", "当前按基础目标显示。": "Mostrando objetivos base.", "删除": "Eliminar", "取消": "Cancelar", "确认删除": "Confirmar eliminación", "删除{name}的运动记录": "Eliminar registro de entrenamiento: {name}", "确认删除{name}的运动记录": "Confirmar eliminación del registro de entrenamiento: {name}", "再次点击“确认删除”将永久移除这条运动记录；点“取消”可保留。": "Haz clic en “Confirmar eliminación” de nuevo para eliminar permanentemente este registro de entrenamiento; haz clic en “Cancelar” para conservarlo.", "已取消删除。": "Eliminación cancelada.", "删除中…": "Eliminando…", "正在删除这条运动记录…": "Eliminando este registro de entrenamiento…", "已删除这条运动记录。": "Registro de entrenamiento eliminado.", "删除失败。": "Error al eliminar.", "今天还没有运动消耗记录。": "No hay registros de calorías quemadas por ejercicio hoy.", "今日运动合计 {calories} kcal，蛋白质额度约 +{protein} g。": "Calorías quemadas hoy por ejercicio: {calories} kcal; margen de proteína aprox. +{protein} g.", "运动记录加载失败。": "No se pudieron cargar los registros de entrenamiento.", "请填写运动名称。": "Introduce un nombre de ejercicio.", "请填写时长，或者直接填消耗千卡。": "Introduce la duración o las calorías quemadas.", "正在记录…": "Registrando…", "已记录：{name} {calories} kcal；今日热量与蛋白质额度已上调（估算）。": "Registrado: {name}, {calories} kcal. Los márgenes de calorías y proteína de hoy aumentaron (estimado).", "记录失败，请稍后再试。": "No se pudo registrar. Inténtalo de nuevo más tarde.", "{name} · {minutes} 分钟 · {calories} kcal（{intensity}）": "{name} · {minutes} min · {calories} kcal ({intensity})", "{slot}：{title}{servings}，{calories} kcal / 蛋白 {protein} g": "{slot}: {title}{servings}, {calories} kcal / proteína {protein} g", " 份": " porciones", "碳水 {value} g": "carbohidratos {value} g", "。理由：{reason}": ". Motivo: {reason}", "慢病提醒：{flags}": "Advertencia por enfermedad crónica: {flags}", "{date} · {dayType} · 合计 {calories} kcal / 蛋白 {protein} g": "{date} · {dayType} · total {calories} kcal / proteína {protein} g", "{label} · 合计 {calories} kcal / 蛋白 {protein} g": "{label} · total {calories} kcal / proteína {protein} g", "餐单": "Plan de comidas", "训练日": "Día de entrenamiento", "休息日": "Día de descanso", "普通日": "Día normal", "正在更新餐单…": "Actualizando plan de comidas…", "已生成 7 天参考食谱。": "Se generó un plan de comidas de referencia de 7 días.", "已生成{day}。营养为估算，请按实际情况确认。": "Se generó {day}. La nutrición es estimada; confírmala con tu comida real.", "暂时无法生成餐单，请先完善身体档案。": "No se pudo generar un plan de comidas. Completa primero tu perfil corporal.", "已保留上一次生成的餐单。": "Se mantuvo el plan de comidas generado anteriormente."});
  const textState = new WeakMap();
  const attrState = new WeakMap();

  function language() {
    const saved = localStorage.getItem(STORAGE_KEY) || "zh-CN";
    return LANGS.includes(saved) ? saved : "zh-CN";
  }

  function interpolate(text, params) {
    if (!params) return text;
    return text.replace(/\{(\w+)\}/g, (match, key) => (
      Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : match
    ));
  }

  function translate(source, lang, params) {
    if (lang === "zh-CN") return interpolate(source, params);
    const dict = dictionaries[lang];
    // 字典尚在按需加载时保留源文案（加载完成后 apply 会统一重译），不先闪回英文。
    if (!dict) return interpolate(source, params);
    const trimmed = source.trim();
    if (!trimmed) return source;
    // 中文为主：当前语种没有对应词条时保留中文源文案，不回退成英文。
    const hit = dict[trimmed];
    if (!hit) return interpolate(source, params);
    return interpolate(source.replace(trimmed, hit), params);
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
    if (!hasLocale(next)) {
      // 首次切到某语种：按需拉取该语种脚本，加载完成后再应用并通知页面。
      return ensureLocale(next).then(() => {
        if (language() !== next) return;
        apply();
        window.dispatchEvent(new CustomEvent("fridgechef:languagechanged", { detail: { language: next } }));
      }).catch(() => {});
    }
    apply();
    window.dispatchEvent(new CustomEvent("fridgechef:languagechanged", { detail: { language: next } }));
    return Promise.resolve();
  }

  function t(source, params) {
    return translate(source, language(), params);
  }

  window.FridgeChefI18n = {
    apply, setLanguage, getLanguage: language, t, dictionaries, languageCodes: LANGS,
  };

  function installObserver() {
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

  function start() {
    const lang = language();
    if (!hasLocale(lang)) {
      // 极端兜底：引导脚本没成功同步加载时，运行时再按需加载一次；成功后重译并装观察器。
      ensureLocale(lang).then(() => {
        if (language() === lang) apply();
        installObserver();
      }).catch(() => { installObserver(); });
      return;
    }
    apply();
    installObserver();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
})();
