/*
 * Мост между окном меню и игрой (Gothic2.exe 2.6 fix, 32 бита).
 *
 * Меню подгружает эту DLL в процесс игры. DLL подменяет обработчик
 * сообщений окна игры и ждёт свои сообщения. Сообщения окна игра
 * разбирает в своём главном потоке, поэтому функции движка вызываем
 * там же, где их вызывает сама игра.
 *
 * Адреса и смещения — из заголовков Union (gothicuef/gothic-api, Gothic_II_Addon).
 *
 * Протокол (совпадает с myrtana_menu/game_bridge.py):
 *   сообщение «MyrtanaMenu.Ping»    → PING_BASE | BRIDGE_VERSION
 *   сообщение «MyrtanaMenu.Command» → wParam = (команда << 24) | аргумент, lParam = значение,
 *                                      ответ — значение или один из RESULT_*
 */

#include <windows.h>

/* Меняй при любом изменении протокола: меню сверяет версию у загруженной DLL */
#define BRIDGE_VERSION  8
#define PING_BASE       0x4D454E00  /* «MEN» + версия */

/* Глобальные переменные движка */
#define ADDR_PLAYER        0x00AB2684  /* oCNpc *oCNpc::player — герой */
#define ADDR_PARSER        0x00AB40C0  /* объект zCParser */
#define ADDR_GAME          0x00AB0884  /* oCGame * */
#define ADDR_TIMER         0x0099B3D4  /* объект zCTimer */
#define ADDR_GODMODE       0x00AB2660  /* int oCNpc::godmode — бессмертие (cheat god) */

/* Методы oCNpc */
#define ADDR_CREATE_ITEMS      0x00730800  /* void CreateItems(int instance, int amount) */
#define ADDR_GET_ATTRIBUTE     0x0072FF20  /* int GetAttribute(int) */
#define ADDR_SET_ATTRIBUTE     0x0072FFF0  /* void SetAttribute(int, int) */
#define ADDR_GET_HITCHANCE     0x0072FF30  /* int GetHitChance(int) */
#define ADDR_SET_HITCHANCE     0x0072FF40  /* void SetHitChance(int, int) */
#define ADDR_GET_TALENT_SKILL  0x007317F0  /* int GetTalentSkill(int) */
#define ADDR_SET_TALENT_SKILL  0x00730F60  /* void SetTalentSkill(int, int) */
#define ADDR_INVENTORY_COUNT   0x0070C970  /* oCNpcInventory::GetAmount(int) */
#define ADDR_IS_IN_INVENTORY    0x007491E0  /* oCNpc::IsInInv(int, int) */
#define ADDR_REMOVE_ITEM       0x007495F0  /* oCNpc::RemoveFromInv(int, int) */
#define ADDR_ITEM_MULTI_SLOT   0x007125A0  /* oCItem::MultiSlot() */
#define ADDR_COMPLETE_HEAL     0x00736720  /* void CompleteHeal() */

/* Время суток и скорость */
#define ADDR_GET_GAME_TIME     0x006C4E70
#define ADDR_SET_GAME_TIME     0x006C4DE0
#define ADDR_SET_MOTION_FACTOR 0x006370B0
#define OFFSET_WORLD_TIMER     0x114

/* Поля oCGame */
#define OFFSET_GAME_TESTMODE   0xB0   /* int game_testmode — режим Marvin */

/* Поиск символов и вызов штатных скриптов */
#define ADDR_STRING_INIT       0x004010C0
#define ADDR_STRING_DESTROY    0x00401160
#define ADDR_GET_SCRIPT_SYMBOL 0x007938D0
#define ADDR_SET_SCRIPT_INT    0x007A1E30
#define ADDR_GET_SCRIPT_INT    0x007A1FE0
#define ADDR_GET_SCRIPT_INDEX  0x00793470
#define ADDR_CALL_SCRIPT       0x007929F0
#define SCRIPT_TYPE_INT        2
#define SCRIPT_TYPE_FUNCTION   5
#define MAX_QUANTITY           100000

/* Поля oCNpc */
#define OFFSET_INVENTORY    0x668  /* oCNpcInventory inventory2 */
#define OFFSET_LEVEL        0x234  /* int level */
#define OFFSET_LEARN_POINTS 0x434  /* unsigned long learn_points */

/* Пределы движка */
#define ATTRIBUTE_COUNT   8   /* ATR_INDEX_MAX */
#define HITCHANCE_MIN     1   /* NPC_HITCHANCE_1H */
#define HITCHANCE_MAX     4   /* NPC_HITCHANCE_CROSSBOW */
#define ENGINE_TALENTS    17  /* предел общей команды; дополнительные навыки перечислены в crafts */

/* Команды */
enum {
    CMD_HERO_IN_WORLD = 1,  /* → 1/0 */
    CMD_GIVE_ITEM,          /* аргумент — номер instance, значение — количество */
    CMD_GET_ATTRIBUTE,      /* аргумент — ATR_* */
    CMD_SET_ATTRIBUTE,
    CMD_GET_HITCHANCE,      /* аргумент — NPC_TALENT_1H..CROSSBOW */
    CMD_SET_HITCHANCE,
    CMD_GET_TALENT_SKILL,   /* аргумент — NPC_TALENT_* */
    CMD_SET_TALENT_SKILL,
    CMD_GET_LEARN_POINTS,
    CMD_SET_LEARN_POINTS,
    CMD_GET_LEVEL,
    CMD_GET_GODMODE,
    CMD_SET_GODMODE,
    CMD_HEAL,
    CMD_GET_CRAFT_LEARNED,  /* аргумент — (профиль << 8) | номер ремесла */
    CMD_LEARN_CRAFT,
    CMD_ADD_XP,
    CMD_GET_TIME,
    CMD_SET_TIME,
    CMD_GET_SPEED,
    CMD_SET_SPEED,
    CMD_GET_ITEM_COUNT,
    CMD_REMOVE_ITEM,
    CMD_GET_EXTRACTION,
    CMD_SET_EXTRACTION,
    CMD_GET_MARVIN,         /* → 1/0 */
    CMD_SET_MARVIN,         /* значение — 1/0 */
};

/* Ответы-ошибки. Это значения, которых не бывает у характеристик героя */
#define RESULT_OK          1
#define RESULT_NO_PLAYER   ((LRESULT)0x80000001)
#define RESULT_BAD_ARGS    ((LRESULT)0x80000002)
#define RESULT_UNKNOWN_CMD ((LRESULT)0x80000003)
#define RESULT_BAD_CRAFT   ((LRESULT)0x80000004)
#define RESULT_SCRIPT      ((LRESULT)0x80000005)
#define RESULT_NO_WORLD    ((LRESULT)0x80000006)
#define RESULT_REMOVE      ((LRESULT)0x80000007)

/* thiscall нельзя объявить в C напрямую: fastcall с пустым вторым
   аргументом даёт ту же раскладку (this в ECX, остальное в стеке). */
typedef void (__fastcall *VoidIntIntFn)(void *self, void *unused, int a, int b);
typedef int  (__fastcall *IntIntFn)(void *self, void *unused, int a);
typedef void (__fastcall *VoidFn)(void *self, void *unused);
typedef int (__fastcall *IntFn)(void *self, void *unused);
typedef void *(__fastcall *PtrIntIntFn)(void *self, void *unused, int a, int b);
typedef void (__fastcall *GetGameTimeFn)(void *self, void *unused, int *day, int *hour, int *minute);
typedef void (__fastcall *SetGameTimeFn)(void *self, void *unused, int day, int hour, int minute);
typedef void (__fastcall *SetMotionFactorFn)(void *self, void *unused, float factor);
typedef void *(__cdecl *CallScriptFn)(void *parser, int index, ...);
typedef void (__fastcall *GetScriptIntFn)(void *symbol, void *unused, int *value, int slot);

#define CALL_VOID_II(addr, npc, a, b) ((VoidIntIntFn)(addr))((npc), NULL, (a), (b))
#define CALL_INT_I(addr, npc, a)      ((IntIntFn)(addr))((npc), NULL, (a))
#define NPC_FIELD(npc, offset)        (*(int *)((char *)(npc) + (offset)))

typedef void (__fastcall *StringInitFn)(void *self, void *unused, const char *text);

typedef struct {
    DWORD name[5];  /* zSTRING */
    void *next;
    int *values;
    int offset;
    DWORD metadata; /* младшие 12 бит — размер, следующие 4 — тип */
} ScriptSymbol;

typedef ScriptSymbol *(__fastcall *GetScriptSymbolFn)(void *self, void *unused, const DWORD *name);
typedef int (__fastcall *GetScriptIndexFn)(void *self, void *unused, const DWORD *name);

#define MAX_CRAFT_TALENTS 2

typedef struct {
    const char *symbol;     /* массив рецептов в скриптах или NULL */
    int slots;              /* ожидаемый размер массива; 0 — какой есть в скриптах */
    int first;
    int last;               /* -1 — до конца массива */
    int talent;             /* номер навыка или 0 */
    /* Константы NPC_TALENT_*: номер навыка берём из скриптов, в модах он разный */
    const char *talent_names[MAX_CRAFT_TALENTS];
    int level;
    BOOL binary_level;
    int skip[2];            /* служебные ячейки без рецептов, -1 — нет */
} Craft;

#define NO_SKIP {-1, -1}

/* Порядок совпадает с CRAFTS["archolos"] в game_bridge.py. Границы взяты из скриптов Архолоса. */
static const Craft archolos_crafts[] = {
    {"PLAYER_TALENT_ALCHEMY",          34,  0, 33, 15, {NULL}, 3, FALSE, {11, 12}},
    {"PLAYER_TALENT_SMITH",           100,  0, 70, 13, {NULL}, 3, FALSE, NO_SKIP},
    {"PLAYER_TALENT_TAKEANIMALTROPHY",  20,  0, 17, 16, {NULL}, 1, FALSE, {16, -1}},
    /* В Архолосе руны не создаются. Доступ к ним даёт четвёртый круг магии. */
    {NULL,                             0,  0, -1,  7, {NULL}, 4, FALSE, NO_SKIP},
    /* Стол писца проверяет навык 21 и наличие исходного свитка. */
    {NULL,                             0,  0, -1, 21, {NULL}, 1, TRUE, NO_SKIP},
    {"PLAYER_TALENT_COOKING",          63,  0, 62,  0, {NULL}, 0, FALSE, NO_SKIP},
    {"PLAYER_TALENT_WISPDETECTOR",      7,  0,  6,  0, {NULL}, 0, FALSE, NO_SKIP},
    /* Рецепты луков и арбалетов находятся в том же массиве, что кузнечные. */
    {"PLAYER_TALENT_SMITH",           100, 71, 97, 19, {NULL}, 3, FALSE, NO_SKIP},
};

/* Готика 2 и её моды на том же exe. Порядок совпадает с CRAFTS["gothic2"] в game_bridge.py.
   Скрипты учителей ставят навык 1 и отмечают рецепты в массиве. Размер массивов
   в модах разный, поэтому берём его из скриптов. Ячейки, которые скрипты не читают,
   ни на что не влияют. */
static const Craft gothic2_crafts[] = {
    {"PLAYER_TALENT_ALCHEMY",          0, 0, -1, 0, {"NPC_TALENT_ALCHEMY"}, 1, FALSE, NO_SKIP},
    {"PLAYER_TALENT_SMITH",            0, 0, -1, 0, {"NPC_TALENT_SMITH"}, 1, FALSE, NO_SKIP},
    /* В неофициальном обновлении шкуры — отдельный навык, рецепты в том же массиве */
    {"PLAYER_TALENT_TAKEANIMALTROPHY", 0, 0, -1, 0,
     {"NPC_TALENT_TAKEANIMALTROPHY", "NPC_TALENT_TAKEANIMALFUR"}, 1, FALSE, NO_SKIP},
    {"PLAYER_TALENT_RUNES",            0, 0, -1, 0, {"NPC_TALENT_RUNES"}, 1, FALSE, NO_SKIP},
    {"PLAYER_TALENT_WISPDETECTOR",     0, 0, -1, 0, {"NPC_TALENT_WISPDETECTOR"}, 1, FALSE, NO_SKIP},
    {"PLAYER_TALENT_FOREIGNLANGUAGE",  0, 0, -1, 0, {"NPC_TALENT_FOREIGNLANGUAGE"}, 1, FALSE, NO_SKIP},
};

/* Номер профиля приходит в битах 8–15 аргумента команды ремёсел */
enum { PROFILE_ARCHOLOS = 0, PROFILE_GOTHIC2 = 1 };

static WNDPROC g_old_proc;
static BOOL g_unicode;
static UINT g_msg_ping;
static UINT g_msg_command;

static ScriptSymbol *find_script_symbol(const char *identifier, int *index)
{
    DWORD name[5];  /* Временный zSTRING */
    void *parser = (void *)ADDR_PARSER;
    ((StringInitFn)ADDR_STRING_INIT)(name, NULL, identifier);
    ScriptSymbol *symbol = ((GetScriptSymbolFn)ADDR_GET_SCRIPT_SYMBOL)(parser, NULL, name);
    if (index != NULL && symbol != NULL)
        *index = ((GetScriptIndexFn)ADDR_GET_SCRIPT_INDEX)(parser, NULL, name);
    ((VoidFn)ADDR_STRING_DESTROY)(name, NULL);
    return symbol;
}

static LRESULT extraction_skill(BOOL set, int value)
{
    if (set && (value < 0 || value > 100))
        return RESULT_BAD_ARGS;

    /* Навык добычи хранится в переменной Архолоса, отдельно от навыков героя. */
    ScriptSymbol *skill = find_script_symbol("HERO_HACKCHANCE", NULL);
    if (skill == NULL || (skill->metadata & 0xFFFF) != ((SCRIPT_TYPE_INT << 12) | 1))
        return RESULT_SCRIPT;

    if (set)
        CALL_VOID_II(ADDR_SET_SCRIPT_INT, skill, value, 0);

    int actual;
    ((GetScriptIntFn)ADDR_GET_SCRIPT_INT)(skill, NULL, &actual, 0);
    return set && actual != value ? RESULT_SCRIPT : actual;
}

/* Значение целочисленной константы скриптов, например NPC_TALENT_SMITH. -1 — нет такой */
static int script_int_constant(const char *identifier)
{
    ScriptSymbol *symbol = find_script_symbol(identifier, NULL);
    if (symbol == NULL || (symbol->metadata & 0xFFFF) != ((SCRIPT_TYPE_INT << 12) | 1))
        return -1;
    int value;
    ((GetScriptIntFn)ADDR_GET_SCRIPT_INT)(symbol, NULL, &value, 0);
    return value;
}

/* Боевой навык героя в процентах.
   «Неофициальное обновление» Готики 2 хранит его по частям в массивах скриптов
   TAL_TRAINING (обучение), TAL_PERMBONUS и TAL_TEMPBONUS (бонус оружия) и при смене
   оружия пересчитывает шанс из них. Поэтому там меняем обучение и вызываем пересчёт
   мода, иначе первая же смена оружия вернёт старое значение. */
static LRESULT set_fight_talent(void *hero, int talent, int value)
{
    CALL_VOID_II(ADDR_SET_HITCHANCE, hero, talent, value);

    ScriptSymbol *training = find_script_symbol("TAL_TRAINING", NULL);
    if (training == NULL)
        return RESULT_OK;  /* Архолос и обычная Готика 2: хватает шанса в движке */
    if (training->values == NULL || ((training->metadata >> 12) & 0xF) != SCRIPT_TYPE_INT ||
        (int)(training->metadata & 0xFFF) <= talent)
        return RESULT_SCRIPT;

    int index = -1;
    ScriptSymbol *update = find_script_symbol("UPDATETALENT_HERO", &index);
    if (update == NULL || index < 0 || ((update->metadata >> 12) & 0xF) != SCRIPT_TYPE_FUNCTION)
        return RESULT_SCRIPT;

    /* Постоянный бонус остаётся как есть, бонус оружия мод прибавит сам */
    int permanent = 0;
    ScriptSymbol *perm = find_script_symbol("TAL_PERMBONUS", NULL);
    if (perm != NULL && perm->values != NULL && (int)(perm->metadata & 0xFFF) > talent)
        permanent = perm->values[talent];

    CALL_VOID_II(ADDR_SET_SCRIPT_INT, training, value - permanent, talent);
    ((CallScriptFn)ADDR_CALL_SCRIPT)((void *)ADDR_PARSER, index, talent);
    return RESULT_OK;
}

/* Навык ремесла: проверить и, если просят, выставить нужный уровень */
static BOOL craft_talent_learned(void *hero, const Craft *craft, int talent, BOOL learn, BOOL *failed)
{
    int level = CALL_INT_I(ADDR_GET_TALENT_SKILL, hero, talent);
    BOOL learned = craft->binary_level ? level == craft->level : level >= craft->level;
    if (learn && !learned) {
        CALL_VOID_II(ADDR_SET_TALENT_SKILL, hero, talent, craft->level);
        level = CALL_INT_I(ADDR_GET_TALENT_SKILL, hero, talent);
        learned = craft->binary_level ? level == craft->level : level >= craft->level;
        if (!learned)
            *failed = TRUE;
    }
    return learned;
}

static LRESULT craft_status(void *hero, int profile, int id, BOOL learn)
{
    const Craft *table;
    int count;
    if (profile == PROFILE_ARCHOLOS) {
        table = archolos_crafts;
        count = ARRAYSIZE(archolos_crafts);
    } else if (profile == PROFILE_GOTHIC2) {
        table = gothic2_crafts;
        count = ARRAYSIZE(gothic2_crafts);
    } else {
        return RESULT_BAD_ARGS;
    }
    if (id < 0 || id >= count)
        return RESULT_BAD_ARGS;
    const Craft *craft = &table[id];

    ScriptSymbol *recipes = NULL;
    int last = craft->last;
    if (craft->symbol != NULL) {
        recipes = find_script_symbol(craft->symbol, NULL);
        if (recipes == NULL || recipes->values == NULL)
            return RESULT_BAD_CRAFT;
        int type = (recipes->metadata >> 12) & 0xF;
        int size = recipes->metadata & 0xFFF;
        if (type != SCRIPT_TYPE_INT || size <= 0 || (craft->slots != 0 && size != craft->slots))
            return RESULT_BAD_CRAFT;
        if (last < 0 || last >= size)
            last = size - 1;
    }

    BOOL learned = TRUE;
    BOOL failed = FALSE;
    if (craft->talent)
        learned = craft_talent_learned(hero, craft, craft->talent, learn, &failed);
    BOOL has_talent = craft->talent != 0;
    for (int i = 0; i < MAX_CRAFT_TALENTS && craft->talent_names[i] != NULL; ++i) {
        int talent = script_int_constant(craft->talent_names[i]);
        /* Второго навыка может не быть: он есть не во всех модах */
        if (talent <= 0)
            continue;
        has_talent = TRUE;
        learned = craft_talent_learned(hero, craft, talent, learn, &failed) && learned;
    }
    if (failed || (craft->talent_names[0] != NULL && !has_talent))
        return RESULT_BAD_CRAFT;

    for (int slot = craft->first; recipes != NULL && slot <= last; ++slot) {
        /* Не меняем служебные ячейки без рецептов или трофеев. */
        if (slot == craft->skip[0] || slot == craft->skip[1])
            continue;
        if (learn && recipes->values[slot] != 1)
            CALL_VOID_II(ADDR_SET_SCRIPT_INT, recipes, 1, slot);
        learned = learned && recipes->values[slot] == 1;
    }
    return learn && !learned ? RESULT_BAD_CRAFT : learned;
}

static int inventory_count(void *hero, int item)
{
    return CALL_INT_I(ADDR_INVENTORY_COUNT, (char *)hero + OFFSET_INVENTORY, item);
}

static LRESULT remove_items(void *hero, int instance, int quantity)
{
    int before = inventory_count(hero, instance);
    if (before <= 0)
        return before == 0 ? 0 : RESULT_REMOVE;

    void *item = ((PtrIntIntFn)ADDR_IS_IN_INVENTORY)(hero, NULL, instance, 1);
    if (item == NULL)
        return RESULT_REMOVE;

    PtrIntIntFn remove = (PtrIntIntFn)ADDR_REMOVE_ITEM;
    int count = before < quantity ? before : quantity;
    if (((IntFn)ADDR_ITEM_MULTI_SLOT)(item, NULL)) {
        remove(hero, NULL, instance, count);
    } else {
        for (int i = 0; i < count; ++i) {
            if (remove(hero, NULL, instance, 1) == NULL)
                break;
        }
    }

    /* Штатный Npc_RemoveInvItems не освобождает возвращённый объект.
       Ответ меню считаем по инвентарю, включая упакованные предметы. */
    int removed = before - inventory_count(hero, instance);
    return removed > 0 && removed <= count ? removed : RESULT_REMOVE;
}

static LRESULT game_time(BOOL set, int minutes)
{
    void *game = *(void **)ADDR_GAME;
    if (game == NULL || *(void **)((char *)game + OFFSET_WORLD_TIMER) == NULL)
        return RESULT_NO_WORLD;
    int day, hour, minute;
    ((GetGameTimeFn)ADDR_GET_GAME_TIME)(game, NULL, &day, &hour, &minute);
    if (!set)
        return hour * 60 + minute;
    ((SetGameTimeFn)ADDR_SET_GAME_TIME)(game, NULL, day, minutes / 60, minutes % 60);
    return RESULT_OK;
}

/* Режим Marvin: тот же флаг, что ставит код «marvin» в окне персонажа */
static LRESULT marvin_mode(BOOL set, int enabled)
{
    void *game = *(void **)ADDR_GAME;
    if (game == NULL)
        return RESULT_NO_WORLD;
    int *testmode = (int *)((char *)game + OFFSET_GAME_TESTMODE);
    if (!set)
        return *testmode != 0;
    *testmode = enabled != 0;
    return RESULT_OK;
}

static LRESULT run_command(int cmd, int arg, int value)
{
    void *hero = *(void **)ADDR_PLAYER;
    if (cmd == CMD_HERO_IN_WORLD)
        return hero != NULL;
    if (hero == NULL)
        return RESULT_NO_PLAYER;

    switch (cmd) {
    case CMD_GIVE_ITEM:
        if (arg <= 0 || value <= 0)
            return RESULT_BAD_ARGS;
        CALL_VOID_II(ADDR_CREATE_ITEMS, hero, arg, value);
        return RESULT_OK;

    case CMD_GET_ATTRIBUTE:
    case CMD_SET_ATTRIBUTE:
        if (arg < 0 || arg >= ATTRIBUTE_COUNT)
            return RESULT_BAD_ARGS;
        if (cmd == CMD_GET_ATTRIBUTE)
            return CALL_INT_I(ADDR_GET_ATTRIBUTE, hero, arg);
        if (value < 0)
            return RESULT_BAD_ARGS;
        CALL_VOID_II(ADDR_SET_ATTRIBUTE, hero, arg, value);
        return RESULT_OK;

    case CMD_GET_HITCHANCE:
    case CMD_SET_HITCHANCE:
        if (arg < HITCHANCE_MIN || arg > HITCHANCE_MAX)
            return RESULT_BAD_ARGS;
        if (cmd == CMD_GET_HITCHANCE)
            return CALL_INT_I(ADDR_GET_HITCHANCE, hero, arg);
        if (value < 0 || value > 100)
            return RESULT_BAD_ARGS;
        return set_fight_talent(hero, arg, value);

    case CMD_GET_TALENT_SKILL:
    case CMD_SET_TALENT_SKILL:
        if (arg <= 0 || arg >= ENGINE_TALENTS)
            return RESULT_BAD_ARGS;
        if (cmd == CMD_GET_TALENT_SKILL)
            return CALL_INT_I(ADDR_GET_TALENT_SKILL, hero, arg);
        if (value < 0 || value > 6)
            return RESULT_BAD_ARGS;
        CALL_VOID_II(ADDR_SET_TALENT_SKILL, hero, arg, value);
        return RESULT_OK;

    case CMD_GET_LEARN_POINTS:
        return NPC_FIELD(hero, OFFSET_LEARN_POINTS);
    case CMD_SET_LEARN_POINTS:
        if (value < 0)
            return RESULT_BAD_ARGS;
        NPC_FIELD(hero, OFFSET_LEARN_POINTS) = value;
        return RESULT_OK;

    case CMD_GET_LEVEL:
        return NPC_FIELD(hero, OFFSET_LEVEL);

    case CMD_GET_GODMODE:
        return *(int *)ADDR_GODMODE != 0;
    case CMD_SET_GODMODE:
        *(int *)ADDR_GODMODE = value != 0;
        return RESULT_OK;

    case CMD_GET_MARVIN:
        return marvin_mode(FALSE, 0);
    case CMD_SET_MARVIN:
        return marvin_mode(TRUE, value);

    case CMD_GET_CRAFT_LEARNED:
    case CMD_LEARN_CRAFT:
        return craft_status(hero, (arg >> 8) & 0xFF, arg & 0xFF, cmd == CMD_LEARN_CRAFT);

    case CMD_ADD_XP: {
        if (value <= 0 || value > MAX_QUANTITY)
            return RESULT_BAD_ARGS;
        int index = -1;
        ScriptSymbol *function = find_script_symbol("B_GIVEPLAYERXP", &index);
        if (function == NULL || index < 0 ||
            (function->metadata & 0xFFFF) != ((SCRIPT_TYPE_FUNCTION << 12) | 1))
            return RESULT_SCRIPT;
        ((CallScriptFn)ADDR_CALL_SCRIPT)((void *)ADDR_PARSER, index, value);
        return RESULT_OK;
    }

    case CMD_GET_TIME:
        return game_time(FALSE, 0);
    case CMD_SET_TIME:
        if (arg >= 24 * 60)
            return RESULT_BAD_ARGS;
        return game_time(TRUE, arg);

    case CMD_GET_SPEED: {
        float speed = *(float *)ADDR_TIMER;
        if (!(speed > 0.0f && speed <= 100.0f))
            return RESULT_NO_WORLD;
        return (int)(speed * 100.0f + 0.5f);
    }
    case CMD_SET_SPEED:
        if (arg < 50 || arg > 300)
            return RESULT_BAD_ARGS;
        ((SetMotionFactorFn)ADDR_SET_MOTION_FACTOR)((void *)ADDR_TIMER, NULL, arg / 100.0f);
        return RESULT_OK;

    case CMD_GET_EXTRACTION:
    case CMD_SET_EXTRACTION:
        return extraction_skill(cmd == CMD_SET_EXTRACTION, value);

    case CMD_GET_ITEM_COUNT:
        if (arg <= 0)
            return RESULT_BAD_ARGS;
        return inventory_count(hero, arg);
    case CMD_REMOVE_ITEM:
        if (arg <= 0 || value <= 0 || value > MAX_QUANTITY)
            return RESULT_BAD_ARGS;
        return remove_items(hero, arg, value);

    case CMD_HEAL:
        ((VoidFn)ADDR_COMPLETE_HEAL)(hero, NULL);
        return RESULT_OK;
    }
    return RESULT_UNKNOWN_CMD;
}

static LRESULT CALLBACK hook_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp)
{
    if (msg == g_msg_ping)
        return PING_BASE | BRIDGE_VERSION;
    if (msg == g_msg_command) {
        int cmd = (int)((wp >> 24) & 0xFF);
        int arg = (int)(wp & 0xFFFFFF);
        return run_command(cmd, arg, (int)lp);
    }
    return g_unicode ? CallWindowProcW(g_old_proc, hwnd, msg, wp, lp)
                     : CallWindowProcA(g_old_proc, hwnd, msg, wp, lp);
}

/* Ищем видимое окно с заголовком, которое принадлежит нашему процессу */
static BOOL CALLBACK find_window_cb(HWND hwnd, LPARAM lp)
{
    DWORD pid = 0;
    GetWindowThreadProcessId(hwnd, &pid);
    if (pid == GetCurrentProcessId() && IsWindowVisible(hwnd) && GetWindowTextLengthW(hwnd) > 0) {
        *(HWND *)lp = hwnd;
        return FALSE;
    }
    return TRUE;
}

static DWORD WINAPI install(LPVOID unused)
{
    (void)unused;
    HWND hwnd = NULL;
    EnumWindows(find_window_cb, (LPARAM)&hwnd);
    if (hwnd == NULL)
        return 1;
    g_msg_ping = RegisterWindowMessageW(L"MyrtanaMenu.Ping");
    g_msg_command = RegisterWindowMessageW(L"MyrtanaMenu.Command");
    /* Окно игры может быть ANSI: подменяем обработчик той же «ширины»,
       иначе Windows начнёт перекодировать ввод с клавиатуры */
    g_unicode = IsWindowUnicode(hwnd);
    g_old_proc = g_unicode
        ? (WNDPROC)SetWindowLongPtrW(hwnd, GWLP_WNDPROC, (LONG_PTR)hook_proc)
        : (WNDPROC)SetWindowLongPtrA(hwnd, GWLP_WNDPROC, (LONG_PTR)hook_proc);
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    /* Внутри DllMain работать с окнами нельзя: делаем это в отдельном потоке */
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        HANDLE t = CreateThread(NULL, 0, install, NULL, 0, NULL);
        if (t)
            CloseHandle(t);
    }
    return TRUE;
}
