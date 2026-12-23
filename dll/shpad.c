/*
 * shpad - XInput gamepad injector for Stranglehold (PC, GOG build).
 *
 * The PC executable still contains Unreal Engine 3's gamepad key names (XboxTypeS_*) and
 * Midway's MwyInput system still evaluates the console control scripts, but the code that
 * polled the pad and produced those key events was compiled out of the PC build.
 *
 * This DLL puts it back:
 *   - it is loaded as DFEngine.dll (the game's ad-engine DLL, a static import of the exe);
 *     the real export is forwarded to DFEngine_orig.dll, so no Wine/Proton override is needed
 *   - it re-points the single call to UWindowsViewport::ProcessInput (in UWindowsClient::Tick)
 *     at a wrapper that runs the original, then polls XInput and feeds XboxTypeS_* events
 *     through the viewport client's own InputKey / InputAxis virtuals - exactly the path the
 *     keyboard and mouse use.
 *
 * Built freestanding (no CRT) with clang + lld-link; see build.sh.
 */
#include <stddef.h>   /* wchar_t (16-bit on this target) */
#include "offsets.h"

typedef unsigned char BYTE;
typedef unsigned short WORD;
typedef unsigned long DWORD;
typedef short SHORT;
typedef int BOOL;
typedef void *HANDLE, *HMODULE, *HWND;
#define WINAPI __stdcall
#define IMPORT __declspec(dllimport)

IMPORT BOOL WINAPI VirtualProtect(void *addr, DWORD size, DWORD prot, DWORD *old);
IMPORT BOOL WINAPI FlushInstructionCache(HANDLE proc, const void *addr, DWORD size);
IMPORT HANDLE WINAPI GetCurrentProcess(void);
IMPORT HMODULE WINAPI GetModuleHandleA(const char *name);
IMPORT HMODULE WINAPI LoadLibraryA(const char *name);
IMPORT void *WINAPI GetProcAddress(HMODULE mod, const char *name);
IMPORT DWORD WINAPI GetModuleFileNameA(HMODULE mod, char *buf, DWORD size);
IMPORT unsigned WINAPI GetPrivateProfileIntA(const char *app, const char *key, int def, const char *file);
IMPORT HANDLE WINAPI CreateFileA(const char *name, DWORD access, DWORD share, void *sa, DWORD disp,
                                 DWORD flags, HANDLE tmpl);
IMPORT BOOL WINAPI WriteFile(HANDLE h, const void *buf, DWORD n, DWORD *written, void *ovl);
IMPORT DWORD WINAPI GetTickCount(void);
typedef struct { void *BaseAddress, *AllocationBase; DWORD AllocationProtect, RegionSize, State, Protect, Type; } MEMORY_BASIC_INFORMATION;
IMPORT DWORD WINAPI VirtualQuery(const void *addr, MEMORY_BASIC_INFORMATION *mbi, DWORD len);
IMPORT DWORD WINAPI GetCurrentProcessId(void);
IMPORT BOOL WINAPI DisableThreadLibraryCalls(HMODULE mod);
IMPORT HWND WINAPI GetForegroundWindow(void);
IMPORT DWORD WINAPI GetWindowThreadProcessId(HWND wnd, DWORD *pid);
IMPORT int __cdecl wsprintfA(char *buf, const char *fmt, ...);

int _fltused = 1;
void *memset(void *d, int c, unsigned n) { BYTE *p = d; while (n--) *p++ = (BYTE)c; return d; }
void *memcpy(void *d, const void *s, unsigned n) { BYTE *p = d; const BYTE *q = s; while (n--) *p++ = *q++; return d; }

/* ---------------------------------------------------------------- XInput */
typedef struct { WORD wButtons; BYTE bLeftTrigger, bRightTrigger; SHORT sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
typedef struct { DWORD dwPacketNumber; XINPUT_GAMEPAD Gamepad; } XINPUT_STATE;
typedef DWORD (WINAPI *XInputGetState_t)(DWORD idx, XINPUT_STATE *st);

/* ------------------------------------------------------- engine interface */
/* FViewportClient virtuals are __thiscall; __fastcall with an unused EDX argument has the same
 * contract (this in ECX, args on the stack, callee pops). FName is passed by value as two dwords. */
typedef BOOL (__fastcall *InputKey_t)(void *self, void *edx, void *viewport, int controller_id,
                                     int key_index, int key_number, int event, float amount);
typedef BOOL (__fastcall *InputAxis_t)(void *self, void *edx, void *viewport, int controller_id,
                                      int key_index, int key_number, float delta, float delta_time);
typedef void (__fastcall *ProcessInput_t)(void *self, void *edx, float delta_time);

enum { IE_Pressed = 0, IE_Released = 1 };
#define VPORT_CLIENT_OFS   0x38   /* UWindowsViewport -> FViewportClient* */
#define VPORT_FVIEWPORT    0x04   /* UWindowsViewport -> FViewport sub-object */
#define VT_INPUTKEY        (0x24 / 4)
#define VT_INPUTAXIS       (0x28 / 4)

/* ------------------------------------------------------------- settings */
static struct {
    int enabled, pad, controller_id, left_dz, right_dz, trigger_threshold, invert_look_y, focus_only, log;
    int glyphs;   /* 0 = keyboard prompts only, 1 = follow last-used device, 2 = always pad glyphs */
    int stick_camera; /* 0 = mouse camera only (stock PC), 1 = right stick while the pad is in use, 2 = always */
    int quit_combo;   /* 1 = holding Back + Start for 2 s quits the game (the menu's Exit is mouse-only on PC) */
    int trace_screens; /* diagnostics: log menu-script actions (if/else/visible/focus...) to shpad.log */
} cfg;


static BYTE *g_exe;
static ProcessInput_t g_orig_process_input;
static XInputGetState_t g_xinput_get_state;
static char g_dir[260];
static HANDLE g_log = (HANDLE)-1;
static int g_log_lines;

static void log_line(const char *fmt, int a, int b, int c, int d)
{
    char line[512]; DWORD w;
    if (g_log == (HANDLE)-1 || g_log_lines > 1500) return;
    int n = wsprintfA(line, fmt, a, b, c, d);
    line[n++] = '\r'; line[n++] = '\n';
    WriteFile(g_log, line, n, &w, 0);
    g_log_lines++;
}
static void logs(const char *fmt, const char *s) { log_line(fmt, (int)s, 0, 0, 0); }

static void path_in_dir(char *out, const char *file)
{
    int i = 0, j = 0;
    while (g_dir[i]) { out[i] = g_dir[i]; i++; }
    while (file[j]) out[i++] = file[j++];
    out[i] = 0;
}

static void load_config(void)
{
    char ini[300];
    path_in_dir(ini, "shpad.ini");
    cfg.enabled           = (int)GetPrivateProfileIntA("Gamepad", "Enabled", 1, ini);
    cfg.pad               = (int)GetPrivateProfileIntA("Gamepad", "Pad", -1, ini);
    cfg.controller_id     = (int)GetPrivateProfileIntA("Gamepad", "ControllerId", -1, ini);
    cfg.left_dz           = (int)GetPrivateProfileIntA("Gamepad", "LeftDeadZone", 7849, ini);
    cfg.right_dz          = (int)GetPrivateProfileIntA("Gamepad", "RightDeadZone", 8689, ini);
    cfg.trigger_threshold = (int)GetPrivateProfileIntA("Gamepad", "TriggerThreshold", 30, ini);
    cfg.invert_look_y     = (int)GetPrivateProfileIntA("Gamepad", "InvertLookY", 0, ini);
    cfg.focus_only        = (int)GetPrivateProfileIntA("Gamepad", "FocusOnly", 1, ini);
    cfg.log               = (int)GetPrivateProfileIntA("Gamepad", "Log", 1, ini);
    cfg.glyphs            = (int)GetPrivateProfileIntA("Gamepad", "Glyphs", 1, ini);
    cfg.stick_camera      = (int)GetPrivateProfileIntA("Gamepad", "StickCamera", 1, ini);
    cfg.quit_combo        = (int)GetPrivateProfileIntA("Gamepad", "QuitCombo", 1, ini);
    cfg.trace_screens     = (int)GetPrivateProfileIntA("Gamepad", "TraceScreens", 0, ini);
    if (cfg.left_dz < 0 || cfg.left_dz > 32000) cfg.left_dz = 7849;
    if (cfg.right_dz < 0 || cfg.right_dz > 32000) cfg.right_dz = 8689;
    /* 0 would never release (release is below the threshold), 255 would never press */
    if (cfg.trigger_threshold < 1) cfg.trigger_threshold = 1;
    if (cfg.trigger_threshold > 254) cfg.trigger_threshold = 254;
}

/* ------------------------------------------------------------ pad state */
typedef struct { DWORD rva; WORD mask; } ButtonMap;
static const ButtonMap k_buttons[] = {
    { SH_RVA_KEY_XboxTypeS_DPad_Up,         0x0001 },
    { SH_RVA_KEY_XboxTypeS_DPad_Down,       0x0002 },
    { SH_RVA_KEY_XboxTypeS_DPad_Left,       0x0004 },
    { SH_RVA_KEY_XboxTypeS_DPad_Right,      0x0008 },
    { SH_RVA_KEY_XboxTypeS_Start,           0x0010 },
    { SH_RVA_KEY_XboxTypeS_Back,            0x0020 },
    { SH_RVA_KEY_XboxTypeS_LeftThumbstick,  0x0040 },
    { SH_RVA_KEY_XboxTypeS_RightThumbstick, 0x0080 },
    { SH_RVA_KEY_XboxTypeS_LeftShoulder,    0x0100 },
    { SH_RVA_KEY_XboxTypeS_RightShoulder,   0x0200 },
    { SH_RVA_KEY_XboxTypeS_A,               0x1000 },
    { SH_RVA_KEY_XboxTypeS_B,               0x2000 },
    { SH_RVA_KEY_XboxTypeS_X,               0x4000 },
    { SH_RVA_KEY_XboxTypeS_Y,               0x8000 },
};
#define NBUTTONS (sizeof(k_buttons) / sizeof(k_buttons[0]))
enum { AX_LX, AX_LY, AX_RX, AX_RY, NAXES };
static const DWORD k_axes[NAXES] = { SH_RVA_KEY_XboxTypeS_LeftX, SH_RVA_KEY_XboxTypeS_LeftY,
                                     SH_RVA_KEY_XboxTypeS_RightX, SH_RVA_KEY_XboxTypeS_RightY };

static struct {
    BYTE connected[4];        /* XInput slots currently answering */
    BYTE any_connected;
    DWORD next_scan;          /* empty slots are probed once a second (slow on real Windows) */
    BYTE button_down[NBUTTONS];
    BYTE lt_down, rt_down;
    float axis[NAXES];
    int announced;
    WORD raw_buttons[4];      /* diagnostics: last logged raw state per slot */
    BYTE raw_lt[4], raw_rt[4];
    int raw_logs;
} st;

typedef struct { void *client; void *viewport; InputKey_t key; InputAxis_t axis; } Target;

/* ------------------------------------------------ last-used input device */
enum { DEV_KEYBOARD, DEV_PAD };
static int g_last_device = DEV_KEYBOARD;
static int g_injecting;          /* set while we feed pad events, so the hooks below ignore them */
static int g_device_switch_logs;
static int g_seen_kbm;            /* any real keyboard/mouse input yet? */
static struct { int sent_keys, mux_keys_inj, mux_axes_inj, mux_keys_real, logged; } dg;

static int fname(DWORD rva, int *index, int *number)
{
    int *g = (int *)(g_exe + rva);
    *index = g[0]; *number = g[1];
    return g[0] != 0;   /* 0 = NAME_None: engine not initialised yet */
}

static int is_key(DWORD rva, int index, int number)
{
    int *g = (int *)(g_exe + rva);
    return g[0] == index && g[1] == number;
}

/* readable key names for the log (all engine KEY_* globals, generated into offsets.h) */
static const char *key_name(int index, int number)
{
    static char buf[24];   /* "name#-2147483648" */
    unsigned i;
    for (i = 0; i < sizeof(k_key_names) / sizeof(k_key_names[0]); i++)
        if (is_key(k_key_names[i].rva, index, number)) return k_key_names[i].name;
    wsprintfA(buf, "name#%d", index);
    return buf;
}

static void note_device(int dev, const char *why, int cid)
{
    if (g_last_device == dev) return;
    g_last_device = dev;
    if (g_device_switch_logs++ < 40)
        log_line("prompts now use %s (%s, controller id %d)",
                 (int)(dev == DEV_PAD ? "gamepad glyphs" : "keyboard/mouse names"), (int)why, cid, 0);
}

static void send_key(Target *t, DWORD rva, int pressed)
{
    int idx, num;
    if (!fname(rva, &idx, &num)) return;
    dg.sent_keys++;
    g_injecting = 1;
    t->key(t->client, 0, t->viewport, cfg.controller_id, idx, num, pressed ? IE_Pressed : IE_Released, 1.0f);
    g_injecting = 0;
}

static void send_axis(Target *t, DWORD rva, float v, float dt)
{
    int idx, num;
    if (!fname(rva, &idx, &num)) return;
    g_injecting = 1;
    t->axis(t->client, 0, t->viewport, cfg.controller_id, idx, num, v, dt);
    g_injecting = 0;
}

/* Real keyboard/mouse input reaches the game through the viewport client's InputKey/InputAxis
 * virtuals (UWooGameViewportClient). We hook those two vtable slots only to notice it. */
static InputKey_t g_orig_vpc_key;
static InputAxis_t g_orig_vpc_axis;

static int g_real_key_logs;

static BOOL __fastcall hk_vpc_key(void *self, void *edx, void *vp, int cid, int ki, int kn, int ev, float amt)
{
    /* MouseXYInput is a synthetic per-frame "cursor position" key, not user activity */
    if (!g_injecting && !is_key(SH_RVA_KEY_MouseXYInput, ki, kn)) {
        if (g_real_key_logs < 40) {
            g_real_key_logs++;
            log_line("real key: %s event=%d controller id %d", (int)key_name(ki, kn), ev, cid, 0);
        }
        if (ev == IE_Pressed) { g_seen_kbm = 1; note_device(DEV_KEYBOARD, key_name(ki, kn), cid); }
    }
    return g_orig_vpc_key(self, edx, vp, cid, ki, kn, ev, amt);
}

static BOOL __fastcall hk_vpc_axis(void *self, void *edx, void *vp, int cid, int ki, int kn, float delta, float dt)
{
    if (!g_injecting && delta != 0.0f && (is_key(SH_RVA_KEY_MouseX, ki, kn) || is_key(SH_RVA_KEY_MouseY, ki, kn))) {
        g_seen_kbm = 1;
        note_device(DEV_KEYBOARD, key_name(ki, kn), cid);
    }
    return g_orig_vpc_axis(self, edx, vp, cid, ki, kn, delta, dt);
}

/* Diagnostics: does injected input actually reach Midway's input handler (InputMux)?
 * UMwyInputHandler::InputKey/InputAxis are UInteraction virtuals: (ControllerId, FName Key, ...). */
typedef BOOL (__fastcall *MuxKey_t)(void *self, void *edx, int cid, int ki, int kn, int ev, float amt);
typedef BOOL (__fastcall *MuxAxis_t)(void *self, void *edx, int cid, int ki, int kn, float delta, float dt);
static MuxKey_t g_orig_mux_key;
static MuxAxis_t g_orig_mux_axis;

static BOOL __fastcall hk_mux_key(void *self, void *edx, int cid, int ki, int kn, int ev, float amt)
{
    if (g_injecting) dg.mux_keys_inj++;
    else if (!is_key(SH_RVA_KEY_MouseXYInput, ki, kn)) dg.mux_keys_real++;
    if (dg.logged < 60 && !is_key(SH_RVA_KEY_MouseXYInput, ki, kn)) {
        dg.logged++;
        log_line("InputMux got key %s event=%d controller id %d (%s)", (int)key_name(ki, kn), ev, cid,
                 (int)(g_injecting ? "from pad" : "real"));
    }
    return g_orig_mux_key(self, edx, cid, ki, kn, ev, amt);
}

static BOOL __fastcall hk_mux_axis(void *self, void *edx, int cid, int ki, int kn, float delta, float dt)
{
    if (g_injecting) dg.mux_axes_inj++;
    return g_orig_mux_axis(self, edx, cid, ki, kn, delta, dt);
}

/* ------------------------------------------------------- button glyphs
 * Prompt text uses tokens (%FIRE%, %LEFTANALOG%, ...) that UWooControllerTokenManager::ReplaceTokens
 * resolves: action -> controller input (via the profile's ControllerLayouts table) -> the
 * localized name in ControllerSettings.[Controls] (PC build: PC*Name keys). The console builds used
 * the XBox*Name keys, which are single characters that Body_font_01 draws as button icons.
 * In pad mode we answer both lookups ourselves, with the layout this mod actually enables. */
typedef struct { wchar_t *data; int num, max; } FString;
typedef FString *(__cdecl *Localize_t)(FString *out, const wchar_t *section, const wchar_t *key,
                                       const wchar_t *package, const wchar_t *lang_ext, int optional);
typedef FString *(__fastcall *ActionName_t)(void *self, void *edx, int action);

/* EControllerInput / EControllerActions order (WooEngineInfo.WooControllerTokenManager) */
enum { CI_START, CI_BACK, CI_LEFTANALOG, CI_RIGHTANALOG, CI_DPADUP, CI_DPADDOWN, CI_DPADLEFT, CI_DPADRIGHT,
       CI_L1, CI_L2, CI_L3, CI_R1, CI_R2, CI_R3, CI_Y, CI_B, CI_A, CI_X, CI_MAX };
enum { CA_NOP, CA_PAUSE, CA_MISSION, CA_MOVEMENT, CA_LOOK, CA_PAIM, CA_HEALTH, CA_BARRAGE, CA_SPIN,
       CA_OFFENSIVE, CA_DEFENSIVE, CA_GRENADE, CA_FIRE, CA_TTIME, CA_PICKUPWEP, CA_SWITCHWEP, CA_CROUCH,
       CA_MOVEMENT2, CA_MAX };

static const wchar_t *const k_xbox_name_key[CI_MAX] = {
    L"XBoxStartButtonName", L"XBoxBackButtonName", L"XBoxLeftAnalogName", L"XBoxRightAnalogName",
    L"XBoxDPadUpName", L"XBoxDPadDownName", L"XBoxDPadLeftName", L"XBoxDPadRightName",
    L"XBoxL1Name", L"XBoxL2Name", L"XBoxL3Name", L"XBoxR1Name", L"XBoxR2Name", L"XBoxR3Name",
    L"XBoxYButtonName", L"XBoxBButtonName", L"XBoxAButtonName", L"XBoxXButtonName",
};
/* used only if localization is missing: the Body_font_01 icon code points, or short text */
static wchar_t k_fallback[CI_MAX][12] = {
    L"\x00AA", L"\x00AB", L"LS", L"RS", L"D-pad Up", L"D-pad Down", L"D-pad Left", L"D-pad Right",
    L"^", L"<", L"\x00B6", L">", L"*", L"\x00BB", L"\x00A7", L"\x00A3", L"\x00A2", L"\x00A5",
};
/* which input each action is on, matching XBoxActions + Movement as patched by patch_startup.py */
static const signed char k_action_input[CA_MAX] = {
    -1, CI_START, CI_BACK, CI_LEFTANALOG, CI_RIGHTANALOG, CI_DPADUP, CI_DPADLEFT, CI_DPADRIGHT,
    CI_DPADDOWN, CI_L2, CI_L1, CI_B, CI_R2, CI_R1, CI_X, CI_A, CI_L3, CI_LEFTANALOG,
};

static FString g_pad_name[CI_MAX];
static int g_pad_names_ready;
static wchar_t g_empty_buf[1];
static FString g_empty = { g_empty_buf, 0, 0 };
static ActionName_t g_orig_action_name;

static int glyphs_active(void)
{
    return cfg.glyphs == 2 || (cfg.glyphs == 1 && g_last_device == DEV_PAD);
}

static void load_pad_names(void)
{
    Localize_t localize = (Localize_t)(g_exe + SH_RVA_LOCALIZE);
    int i;
    if (g_pad_names_ready) return;
    g_pad_names_ready = 1;
    for (i = 0; i < CI_MAX; i++) {
        FString s = { 0, 0, 0 };
        localize(&s, L"Controls", k_xbox_name_key[i], L"ControllerSettings", 0, 1 /* optional */);
        if (s.data && s.num > 1) {
            g_pad_name[i] = s;          /* engine-allocated; kept for the life of the process */
        } else {
            int n = 0;
            while (k_fallback[i][n]) n++;
            g_pad_name[i].data = k_fallback[i]; g_pad_name[i].num = n + 1; g_pad_name[i].max = n + 1;
        }
    }
    log_line("pad prompt names loaded (A button -> U+%04X)", g_pad_name[CI_A].data ? g_pad_name[CI_A].data[0] : 0, 0, 0, 0);
}

/* replaces the call to GetActionButtonName(action) inside ReplaceTokens */
static FString *__fastcall hk_action_name(void *self, void *edx, int action)
{
    if (glyphs_active()) {
        int in = (action >= 0 && action < CA_MAX) ? k_action_input[action] : -1;
        if (in < 0) return &g_empty;
        load_pad_names();
        return &g_pad_name[in];
    }
    return g_orig_action_name(self, edx, action);
}

/* replaces ReplaceTokens' inline LocalizedButtonMappings[index] read (for %BUTTON% tokens) */
static FString *__fastcall hk_button_name(void *self, void *edx, int index)
{
    if (glyphs_active() && index >= 0 && index < CI_MAX) {
        load_pad_names();
        return &g_pad_name[index];
    }
    return *(FString **)((BYTE *)self + SH_TOKEN_LOCALIZED_ARRAY_OFS) + index;
}

/* A few PC strings hard-code key names instead of using tokens (strings.eng: Press_Start =
 * "Press ENTER", tips_PressAContinue = "Press SPACEBAR to Continue", ...). In pad mode we post-
 * process ReplaceTokens' output: the PC Start word becomes the Start icon and the PC accept word
 * (SPACEBAR, the PC name of the L2 slot) becomes the A icon. The words come from the game's own
 * localized PC names, so this follows the language. */
typedef FString *(__fastcall *ReplaceTokens_t)(void *self, void *edx, FString *out, const FString *in);
static ReplaceTokens_t g_orig_replace_tokens;

static int is_word_char(wchar_t c)
{
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c > 0x7F;
}

/* whole-word, case-sensitive, in place; `rep` must not be longer than `word` */
static int replace_word(FString *s, const FString *word, const FString *rep)
{
    int n, wl, rl, i = 0, o = 0, k, hits = 0;
    wchar_t *d;
    if (!s || !s->data || s->num <= 1 || !word || !word->data || !rep || !rep->data) return 0;
    n = s->num - 1; wl = word->num - 1; rl = rep->num - 1;
    if (wl <= 0 || rl <= 0 || rl > wl || n == wl) return 0;   /* n == wl: a bare key label, leave it */
    d = s->data;
    while (i < n) {
        int match = i + wl <= n && (i == 0 || !is_word_char(d[i - 1])) && (i + wl == n || !is_word_char(d[i + wl]));
        for (k = 0; match && k < wl; k++) if (d[i + k] != word->data[k]) match = 0;
        if (match) {
            for (k = 0; k < rl; k++) d[o++] = rep->data[k];
            i += wl; hits++;
        } else {
            d[o++] = d[i++];
        }
    }
    d[o] = 0;
    s->num = o + 1;
    return hits;
}

/* These hard-coded prompts are drawn in fonts without the button icons (the title screen uses
 * Header_font_01, where U+00AA is a plain superscript "a"), so they get button *names* instead. */
static wchar_t k_text_start[] = L"START";
static wchar_t k_text_a[] = L"A";
static FString g_text_start = { k_text_start, 6, 6 };
static FString g_text_a = { k_text_a, 2, 2 };

static FString *__fastcall hk_replace_tokens(void *self, void *edx, FString *out, const FString *in)
{
    FString *r = g_orig_replace_tokens(self, edx, out, in);
    if (r && glyphs_active()) {
        FString *pc = *(FString **)((BYTE *)self + SH_TOKEN_LOCALIZED_ARRAY_OFS);
        int count = *(int *)((BYTE *)self + SH_TOKEN_LOCALIZED_ARRAY_OFS + 4);   /* TArray Num */
        if (pc && count > CI_START && count > CI_L2) {
            replace_word(r, &pc[CI_START], &g_text_start);   /* "Press ENTER"    -> "Press START" */
            replace_word(r, &pc[CI_L2], &g_text_a);          /* "Press SPACEBAR" -> "Press A"     */
        }
    }
    return r;
}

/* ------------------------------------------------------------ stick camera
 * The third-person camera family calls UpdateYawAndPitchFromMouseInput instead of
 * UpdateYawAndPitchFromInput (stick: Desire_CameraOrbitX/Y) whenever engine-info vt+0xF0 is
 * non-zero (0x5D7A20). On PC that virtual is a stub returning 1; consoles returned 0. */
static int __fastcall hk_use_mouse_camera(void *self, void *edx)
{
    (void)self; (void)edx;
    if (cfg.stick_camera == 2 || (cfg.stick_camera == 1 && g_last_device == DEV_PAD)) return 0;
    return 1;
}

/* Standoffs: the reticle update moves the reticle by the right stick, as on console, but the PC
 * build then overwrites the position with the mouse cursor every frame, which undoes the stick.
 * Drop that overwrite whenever the stick camera is in use. */
typedef void (__fastcall *ReticleSetPos_t)(void *self, void *edx, float x, float y);

static void __fastcall hk_reticle_mouse_pos(void *self, void *edx, float x, float y)
{
    if (!hk_use_mouse_camera(0, 0)) return;
    ((ReticleSetPos_t)(g_exe + SH_RVA_RETICLE_SET_POS))(self, edx, x, y);
}

static void radial(SHORT sx, SHORT sy, int dz, float *ox, float *oy)
{
    float x = sx < -32767 ? -32767.0f : (float)sx;
    float y = sy < -32767 ? -32767.0f : (float)sy;
    float mag = __builtin_sqrtf(x * x + y * y);
    if (mag <= (float)dz) { *ox = *oy = 0.0f; return; }
    float m = (mag - (float)dz) / (32767.0f - (float)dz);
    if (m > 1.0f) m = 1.0f;
    *ox = x / mag * m;
    *oy = y / mag * m;
}

/* Bring everything we have pressed back to neutral. */
static void neutralize(Target *t, float dt)
{
    unsigned i;
    for (i = 0; i < NBUTTONS; i++)
        if (st.button_down[i]) { send_key(t, k_buttons[i].rva, 0); st.button_down[i] = 0; }
    if (st.lt_down) { send_key(t, SH_RVA_KEY_XboxTypeS_LeftTrigger, 0); st.lt_down = 0; }
    if (st.rt_down) { send_key(t, SH_RVA_KEY_XboxTypeS_RightTrigger, 0); st.rt_down = 0; }
    for (i = 0; i < NAXES; i++)
        if (st.axis[i] != 0.0f) { send_axis(t, k_axes[i], 0.0f, dt); st.axis[i] = 0.0f; }
}

static int trigger(int value, BYTE *down)
{
    int thr = cfg.trigger_threshold;
    if (!*down && value > thr) *down = 1;
    else if (*down && value < (thr > 10 ? thr - 10 : thr)) *down = 0;
    return *down;
}

static int window_focused(void)
{
    DWORD pid = 0;
    HWND w = GetForegroundWindow();
    if (!w) return 0;
    GetWindowThreadProcessId(w, &pid);
    return pid == GetCurrentProcessId();
}

static int load_xinput(void)
{
    static const char *dlls[] = { "xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll" };
    static int tried;
    unsigned i;
    if (g_xinput_get_state || tried) return g_xinput_get_state != 0;
    tried = 1;
    for (i = 0; i < 3; i++) {
        HMODULE m = LoadLibraryA(dlls[i]);
        if (m && (g_xinput_get_state = (XInputGetState_t)GetProcAddress(m, "XInputGetState"))) {
            logs("xinput: using %s", dlls[i]);
            return 1;
        }
    }
    log_line("xinput: no XInput DLL could be loaded", 0, 0, 0, 0);
    return 0;
}

/* Run the same command as the main menu's (mouse-only) Exit item: GEngine->Exec(L"Quit", *GLog) */
typedef BOOL (__fastcall *Exec_t)(void *self, void *edx, const wchar_t *cmd, void *out_device);

static void quit_game(void)
{
    BYTE *engine = *(BYTE **)(g_exe + SH_RVA_GENGINE);
    void *glog = *(void **)(g_exe + SH_RVA_GLOG);
    void *fexec;
    if (!engine || !glog) return;
    fexec = engine + SH_ENGINE_FEXEC_OFS;
    log_line("Back+Start held: quitting the game", 0, 0, 0, 0);
    ((Exec_t)(*(void ***)fexec)[2])(fexec, 0, L"Quit", glog);
}

static void check_quit_combo(WORD buttons)
{
    static DWORD held_since;
    static int fired;
    DWORD now = GetTickCount();
    if ((buttons & 0x0030) != 0x0030) { held_since = 0; fired = 0; return; }   /* Start | Back */
    if (!held_since) { held_since = now ? now : 1; return; }
    if (!fired && now - held_since >= 2000) { fired = 1; quit_game(); }
}

static void pad_frame(BYTE *wviewport, float dt)
{
    XINPUT_STATE xs;
    Target t;
    void **vt;
    unsigned i;
    int ok = 0;

    t.client = *(void **)(wviewport + VPORT_CLIENT_OFS);
    if (!t.client) {
        /* no client to release keys to: forget them, so the next client gets no stray releases */
        memset(st.button_down, 0, sizeof(st.button_down));
        st.lt_down = st.rt_down = 0;
        memset(st.axis, 0, sizeof(st.axis));
        return;
    }
    if (!load_xinput()) return;
    t.viewport = wviewport + VPORT_FVIEWPORT;
    vt = *(void ***)t.client;
    t.key = (InputKey_t)vt[VT_INPUTKEY];
    t.axis = (InputAxis_t)vt[VT_INPUTAXIS];

    if (cfg.focus_only && !window_focused()) { neutralize(&t, dt); return; }

    /* Poll every connected pad and merge them. Wine often exposes the same physical controller
     * twice (e.g. Steam's virtual Xbox pad plus the raw device), and only one of them may be live. */
    {
        XINPUT_STATE one;
        DWORD now = GetTickCount();
        /* next_scan == 0: never scanned yet (a plain signed compare against 0 fails while
         * GetTickCount() is above 2^31, i.e. ~24.8-49.7 days of uptime) */
        int scan = !st.next_scan || (int)(now - st.next_scan) >= 0;
        unsigned best_l = 0, best_r = 0;   /* squared magnitudes; xs starts centred */
        if (scan) st.next_scan = (now + 1000) | 1;   /* never 0 */
        memset(&xs, 0, sizeof(xs));
        for (i = 0; i < 4; i++) {
            if (cfg.pad >= 0 && (int)i != cfg.pad) continue;
            if (!st.connected[i] && !scan) continue;
            if (g_xinput_get_state(i, &one) != 0) {
                if (st.connected[i]) { log_line("pad %d disconnected", (int)i, 0, 0, 0); st.connected[i] = 0; }
                continue;
            }
            if (!st.connected[i]) {
                st.connected[i] = 1;
                log_line("pad %d connected (sending as controller id %d)", (int)i, cfg.controller_id, 0, 0);
                /* start in pad mode (the title screen is built before any button press),
                 * unless the player has already used the keyboard or mouse */
                if (!g_seen_kbm) note_device(DEV_PAD, "pad connected", cfg.controller_id);
            }
            ok = 1;
            /* diagnostics: log the first button/trigger changes each slot reports */
            if ((one.Gamepad.wButtons != st.raw_buttons[i] ||
                 (one.Gamepad.bLeftTrigger > 30) != (st.raw_lt[i] > 30) ||
                 (one.Gamepad.bRightTrigger > 30) != (st.raw_rt[i] > 30)) && st.raw_logs < 40) {
                st.raw_logs++;
                log_line("pad %d raw: buttons=%04X LT=%d RT=%d", (int)i, one.Gamepad.wButtons,
                         one.Gamepad.bLeftTrigger, one.Gamepad.bRightTrigger);
            }
            st.raw_buttons[i] = one.Gamepad.wButtons;
            st.raw_lt[i] = one.Gamepad.bLeftTrigger; st.raw_rt[i] = one.Gamepad.bRightTrigger;
            /* merge: buttons OR'd, triggers max, each stick taken from the pad pushing it furthest */
            xs.Gamepad.wButtons |= one.Gamepad.wButtons;
            if (one.Gamepad.bLeftTrigger > xs.Gamepad.bLeftTrigger) xs.Gamepad.bLeftTrigger = one.Gamepad.bLeftTrigger;
            if (one.Gamepad.bRightTrigger > xs.Gamepad.bRightTrigger) xs.Gamepad.bRightTrigger = one.Gamepad.bRightTrigger;
            {
                /* unsigned: 2 * 32768^2 = 2^31 does not fit a 32-bit long */
                int lx = one.Gamepad.sThumbLX, ly = one.Gamepad.sThumbLY;
                int rx = one.Gamepad.sThumbRX, ry = one.Gamepad.sThumbRY;
                unsigned l = (unsigned)(lx * lx) + (unsigned)(ly * ly);
                unsigned r = (unsigned)(rx * rx) + (unsigned)(ry * ry);
                if (l > best_l) { best_l = l; xs.Gamepad.sThumbLX = one.Gamepad.sThumbLX; xs.Gamepad.sThumbLY = one.Gamepad.sThumbLY; }
                if (r > best_r) { best_r = r; xs.Gamepad.sThumbRX = one.Gamepad.sThumbRX; xs.Gamepad.sThumbRY = one.Gamepad.sThumbRY; }
            }
        }
        if (!ok) {
            if (st.any_connected) { st.any_connected = 0; neutralize(&t, dt); }
            return;
        }
        st.any_connected = 1;
    }
    if (!st.announced) {
        int idx, num;
        fname(SH_RVA_KEY_XboxTypeS_A, &idx, &num);
        log_line("first injection: client=%08X viewport=%08X KEY_XboxTypeS_A=(%d,%d)",
                 (int)t.client, (int)t.viewport, idx, num);
        st.announced = 1;
    }

    if (cfg.quit_combo) check_quit_combo(xs.Gamepad.wButtons);

    /* buttons */
    for (i = 0; i < NBUTTONS; i++) {
        BYTE down = (xs.Gamepad.wButtons & k_buttons[i].mask) != 0;
        if (down != st.button_down[i]) {
            st.button_down[i] = down;
            if (down) note_device(DEV_PAD, "pad button", cfg.controller_id);
            send_key(&t, k_buttons[i].rva, down);
        }
    }
    /* triggers are digital in every MwyInput script (Press/Rise) */
    {
        BYTE lt = st.lt_down, rt = st.rt_down;
        if (trigger(xs.Gamepad.bLeftTrigger, &st.lt_down) != lt) {
            if (st.lt_down) note_device(DEV_PAD, "pad LT", cfg.controller_id);
            send_key(&t, SH_RVA_KEY_XboxTypeS_LeftTrigger, st.lt_down);
        }
        if (trigger(xs.Gamepad.bRightTrigger, &st.rt_down) != rt) {
            if (st.rt_down) note_device(DEV_PAD, "pad RT", cfg.controller_id);
            send_key(&t, SH_RVA_KEY_XboxTypeS_RightTrigger, st.rt_down);
        }
    }
    /* sticks: engine convention is up = negative Y (scripts: LeftY > 0.5 => "down") */
    {
        float v[NAXES];
        radial(xs.Gamepad.sThumbLX, xs.Gamepad.sThumbLY, cfg.left_dz, &v[AX_LX], &v[AX_LY]);
        radial(xs.Gamepad.sThumbRX, xs.Gamepad.sThumbRY, cfg.right_dz, &v[AX_RX], &v[AX_RY]);
        v[AX_LY] = -v[AX_LY];
        v[AX_RY] = cfg.invert_look_y ? v[AX_RY] : -v[AX_RY];
        /* a deliberate stick push (not drift just past the dead zone) counts as pad activity */
        for (i = 0; i < NAXES; i++)
            if ((v[i] > 0.3f || v[i] < -0.3f) && st.axis[i] <= 0.3f && st.axis[i] >= -0.3f)
                note_device(DEV_PAD, "pad stick", cfg.controller_id);
        for (i = 0; i < NAXES; i++) {
            /* resend while deflected (survives input-history clears), plus one 0 on release */
            if (v[i] != 0.0f || st.axis[i] != 0.0f) send_axis(&t, k_axes[i], v[i], dt);
            st.axis[i] = v[i];
        }
    }
}

static void __fastcall hk_process_input(void *self, void *edx, float dt)
{
    static DWORD next_summary;
    static int last_sent = -1;
    DWORD now;
    g_orig_process_input(self, edx, dt);
    pad_frame((BYTE *)self, dt);
    now = GetTickCount();
    if (!next_summary || (int)(now - next_summary) >= 0) {
        next_summary = (now + 5000) | 1;
        if (dg.sent_keys != last_sent) {
            last_sent = dg.sent_keys;
            log_line("summary: pad key events sent=%d, reached InputMux=%d (pad axis events reaching it=%d, real keys=%d)",
                     dg.sent_keys, dg.mux_keys_inj, dg.mux_axes_inj, dg.mux_keys_real);
        }
    }
}

/* ----------------------------------------------------------------- setup */
static int bytes_match(const BYTE *at, const BYTE *expect, int n, const char *what)
{
    int i;
    for (i = 0; i < n; i++)
        if (at[i] != expect[i]) {
            log_line("%s: bytes differ at +%d (%02X, expected %02X) - skipped", (int)what, i, at[i], expect[i]);
            return 0;
        }
    return 1;
}

static int write_code(BYTE *at, const BYTE *src, int n)
{
    DWORD old;
    int i;
    if (!VirtualProtect(at, n, 0x40 /* PAGE_EXECUTE_READWRITE */, &old)) return 0;
    for (i = 0; i < n; i++) at[i] = src[i];
    VirtualProtect(at, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, n);
    return 1;
}

/* re-point an existing "call rel32" at `site` to `target` */
static int redirect_call(DWORD rva, const BYTE *expect, void *target, const char *what)
{
    BYTE *site = g_exe + rva, patch[5];
    int rel;
    if (!bytes_match(site, expect, 5, what)) return 0;
    rel = (int)((BYTE *)target - (site + 5));
    patch[0] = 0xE8;
    patch[1] = (BYTE)rel; patch[2] = (BYTE)(rel >> 8); patch[3] = (BYTE)(rel >> 16); patch[4] = (BYTE)(rel >> 24);
    return write_code(site, patch, 5);
}

static int hook_vtable_slot(DWORD slot_rva, DWORD expect_rva, void *hook, void **orig)
{
    void **slot = (void **)(g_exe + slot_rva);
    DWORD old;
    if (*slot != (void *)(g_exe + expect_rva)) {
        log_line("vtable slot %08X holds %08X, expected %08X - skipped", (int)slot, (int)*slot, (int)(g_exe + expect_rva), 0);
        return 0;
    }
    if (!VirtualProtect(slot, 4, 0x04 /* PAGE_READWRITE */, &old)) return 0;
    *orig = *slot;
    *slot = hook;
    VirtualProtect(slot, 4, old, &old);
    return 1;
}

/* ------------------------------------------------------- menu-script tracer (diagnostics)
 * Every Screen*Action (the WooScreenSet menu scripts' instructions) is initialised through one
 * shared vtable slot-1 method at 0x9B95E0 before it runs; If/Else bodies are only queued when
 * their condition passes, so this sees exactly the executed path. We replace that leaf method
 * with an identical re-implementation that also logs page-relative offsets, which
 * tools/screenset.py can map back to element names. */
static int g_trace_lines;

static BYTE *screen_page_base(BYTE *p)
{
    /* scan back (<= 1 MB) for the page's 'SDAT' header, checking each 4 KB page is readable */
    MEMORY_BASIC_INFORMATION mbi;
    BYTE *q = (BYTE *)((DWORD)p & ~3u), *page = 0;
    BYTE *limit = (DWORD)p > 0x100000 ? p - 0x100000 : 0;
    for (; q > limit; q -= 4) {
        if (!page || q < page) {
            if (!VirtualQuery(q, &mbi, sizeof(mbi)) || mbi.State != 0x1000 /* MEM_COMMIT */ ||
                (mbi.Protect & 0x101 /* PAGE_NOACCESS | PAGE_GUARD */))
                return 0;
            page = (BYTE *)mbi.BaseAddress;            /* start of the 4 KB page holding q */
        }
        if (*(DWORD *)q == 0x53444154u && *(WORD *)(q + 4) == 1) return q;   /* 'SDAT', version 1 */
    }
    return 0;
}

/* true if [a, a + n) is committed, readable memory (n small: at most one region boundary matters) */
static int readable(DWORD a, DWORD n)
{
    MEMORY_BASIC_INFORMATION mbi;
    if (!VirtualQuery((const void *)a, &mbi, sizeof(mbi)) || mbi.State != 0x1000 /* MEM_COMMIT */ ||
        (mbi.Protect & 0x101 /* PAGE_NOACCESS | PAGE_GUARD */))
        return 0;
    return a + n <= (DWORD)mbi.BaseAddress + mbi.RegionSize;
}

static DWORD rel(BYTE *base, DWORD v)
{
    return (v >= (DWORD)base && v < (DWORD)base + 0x100000) ? v - (DWORD)base : v;
}

static const char *op_name(int op)
{
    switch (op) {
    case 1000: case 1014: case 1071: return "SetFocus";
    case 1002: case 1008: case 1009: return "Visible";
    case 1026: return "SetForward";
    case 1027: case 1073: return "Enable";
    case 1035: case 1036: case 1039: case 1040: return "If";
    case 1065: return "Else";
    case 1004: case 1032: case 1076: return "SendObjectEvent";
    case 1007: case 1072: return "SetScreenVisible";
    }
    return op >= 11000 ? "GameAction" : 0;
}

static void trace_action(BYTE *script, int index, DWORD args, int opcode)
{
    char line[420];
    const char *nm = op_name(opcode);
    BYTE *base;
    int n, k, cnt;
    if (!nm || g_trace_lines >= 900 || !script) return;
    base = screen_page_base(script);
    if (!base) return;
    g_trace_lines++;
    n = wsprintfA(line, "scr page=%X h=+%X i=%d op=%d %s(", rel(base, *(DWORD *)(base + 0x14)),
                  (DWORD)(script - base), index, opcode, nm);
    if (args && args < 0x100000) args += (DWORD)base;      /* still an offset (not fixed up) */
    if (args >= (DWORD)base && args < (DWORD)base + 0x100000 && readable(args, 4)) {
        cnt = *(int *)args;
        for (k = 0; k < cnt && k < 4; k++) {
            DWORD a;
            if (!readable(args + 4 + 4 * k, 4)) break;
            a = *(DWORD *)(args + 4 + 4 * k);
            if (a && a < 0x100000) a += (DWORD)base;
            if (a >= (DWORD)base && a < (DWORD)base + 0x100000 && readable(a, 8)) {
                int kind = *(int *)a, v = *(int *)(a + 4);
                if (kind == 10 || kind == 6) n += wsprintfA(line + n, "%sobj+%X", k ? ", " : "", rel(base, (DWORD)v));
                else n += wsprintfA(line + n, "%sk%d:%d", k ? ", " : "", kind, v);
            }
        }
    }
    line[n++] = ')'; line[n] = 0;
    log_line("%s", (int)line, 0, 0, 0);
}

/* setup(script = handler block, index, owner = runtime object, opcode, args, ctx): the caller
 * (0x9B37B0) passes the owning element third and the argument list fifth; If::Run reads +0x28. */
static BYTE __fastcall hk_action_setup(BYTE *self, void *edx, BYTE *script, int index, DWORD owner,
                                       int opcode, DWORD args, DWORD ctx)
{
    /* identical to the original 0x9B95E0 */
    *(BYTE **)(self + 0x14) = script;
    *(int *)(self + 0x0c) = opcode;
    *(int *)(self + 0x18) = index;
    *(DWORD *)(self + 0x20) = ctx;
    *(DWORD *)(self + 0x24) = owner;
    *(DWORD *)(self + 0x28) = args;
    self[0x10] = 1;
    self[0x11] = 1;
    (void)edx;
    if (cfg.trace_screens) trace_action(script, index, args, opcode);
    return 1;   /* the original leaves al = 1 (mov al,1 for the two flag stores) */
}

static void install_screen_tracer(void)
{
    static const BYTE expect[8] = SH_ACTION_SETUP_BYTES;
    BYTE *site = g_exe + SH_RVA_ACTION_SETUP, jmp[5];
    int rel32;
    if (!bytes_match(site, expect, 8, "action setup")) return;
    rel32 = (int)((BYTE *)hk_action_setup - (site + 5));
    jmp[0] = 0xE9; jmp[1] = (BYTE)rel32; jmp[2] = (BYTE)(rel32 >> 8); jmp[3] = (BYTE)(rel32 >> 16); jmp[4] = (BYTE)(rel32 >> 24);
    log_line("menu-script tracer %s", (int)(write_code(site, jmp, 5) ? "installed" : "FAILED"), 0, 0, 0);
}

/* ------------------------------------------------------------ menu button icons
 * The PC menu renderer refuses to draw any quad textured with a pad-button icon: the POLY draw
 * (0x6DC770) _stricmp()s the texture name against 13 names (Generic_Elements-Nav_A/B/X/Y,
 * Xbox_Back/Start/LB/RB/LT/RT/LA/RA, _HudElements-SB_IconBackingFill) and skips the draw on a
 * match. The menu scripts still pick the Xbox icons (their platform checks were compiled into
 * constants), so the prompt bars only lack the icons. The compare function is loaded once with
 * `mov esi, [IAT _stricmp]`; we point that load at our own slot. While pad glyphs are active the
 * compare never matches and the icons draw. */
typedef int (__cdecl *StrCmp_t)(const char *, const char *);
static int __cdecl hk_icon_name_cmp(const char *a, const char *b)
{
    if (glyphs_active()) return 1;
    return (*(StrCmp_t *)(g_exe + SH_RVA_ICON_FILTER_IAT))(a, b);
}
static StrCmp_t g_icon_cmp_slot;

static int install_icon_filter_hook(void)
{
    static const BYTE expect[8] = SH_ICON_FILTER_BYTES;
    BYTE *site = g_exe + SH_RVA_ICON_FILTER;
    DWORD slot = (DWORD)&g_icon_cmp_slot;
    if (!bytes_match(site, expect, 8, "menu icon filter")) return 0;
    if (*(DWORD *)(site + 8) != (DWORD)(g_exe + SH_RVA_ICON_FILTER_IAT)) {
        log_line("menu icon filter: unexpected compare import %08X - not hooking", (int)*(DWORD *)(site + 8), 0, 0, 0);
        return 0;
    }
    g_icon_cmp_slot = hk_icon_name_cmp;
    return write_code(site + 8, (const BYTE *)&slot, 4);
}

static void install_glyph_hooks(void)
{
    static const BYTE action_call[5] = SH_TOKEN_ACTION_CALL_BYTES;
    static const BYTE button_site[19] = SH_TOKEN_BUTTON_SITE_BYTES;
    BYTE *site = g_exe + SH_RVA_TOKEN_BUTTON_SITE;
    BYTE patch[19];
    int rel, ok = 1;

    /* %ACTION% tokens: ReplaceTokens -> GetActionButtonName(action) */
    g_orig_action_name = (ActionName_t)(g_exe + SH_RVA_TOKEN_ACTION_FN);
    ok &= redirect_call(SH_RVA_TOKEN_ACTION_CALL, action_call, (void *)hk_action_name, "action token call");

    /* %BUTTON% tokens: replace the inline array read with a call, keeping the flags/eax contract
     *   mov eax,[esi] ; mov ecx,[esp+10h] ; push eax ; call hk_button_name ; cmp [eax+4],ebx ; nop x4 */
    if (bytes_match(site, button_site, 19, "button token lookup")) {
        rel = (int)((BYTE *)hk_button_name - (site + 7 + 5));
        patch[0] = 0x8B; patch[1] = 0x06;
        patch[2] = 0x8B; patch[3] = 0x4C; patch[4] = 0x24; patch[5] = 0x10;
        patch[6] = 0x50;
        patch[7] = 0xE8;
        patch[8] = (BYTE)rel; patch[9] = (BYTE)(rel >> 8); patch[10] = (BYTE)(rel >> 16); patch[11] = (BYTE)(rel >> 24);
        patch[12] = 0x39; patch[13] = 0x58; patch[14] = 0x04;
        patch[15] = patch[16] = patch[17] = patch[18] = 0x90;
        ok &= write_code(site, patch, 19);
    } else {
        ok = 0;
    }
    /* hard-coded "Press ENTER"-style strings: wrap every ReplaceTokens call */
    {
        unsigned i;
        BYTE expect[5];
        g_orig_replace_tokens = (ReplaceTokens_t)(g_exe + SH_RVA_REPLACE_TOKENS);
        for (i = 0; i < sizeof(k_replace_tokens_calls) / sizeof(k_replace_tokens_calls[0]); i++) {
            BYTE *c = g_exe + k_replace_tokens_calls[i];
            int r = (int)((g_exe + SH_RVA_REPLACE_TOKENS) - (c + 5));
            expect[0] = 0xE8; expect[1] = (BYTE)r; expect[2] = (BYTE)(r >> 8); expect[3] = (BYTE)(r >> 16); expect[4] = (BYTE)(r >> 24);
            ok &= redirect_call(k_replace_tokens_calls[i], expect, (void *)hk_replace_tokens, "ReplaceTokens call");
        }
    }
    log_line("button prompt glyph hooks %s (mode %d)", (int)(ok ? "installed" : "INCOMPLETE"), cfg.glyphs, 0, 0);
    log_line("menu icon filter hook %s", (int)(install_icon_filter_hook() ? "installed" : "FAILED"), 0, 0, 0);
}

static int install_hook(void)
{
    static const BYTE expect[5] = SH_PROCESSINPUT_CALL_BYTES;
    BYTE *nt;
    DWORD ts;

    g_exe = (BYTE *)GetModuleHandleA(0);
    nt = g_exe + *(int *)(g_exe + 0x3c);
    ts = *(DWORD *)(nt + 8);
    if (ts != SH_EXE_TIMESTAMP) {
        log_line("unsupported executable (timestamp %08X, expected %08X) - not hooking", (int)ts, SH_EXE_TIMESTAMP, 0, 0);
        return 0;
    }
    g_orig_process_input = (ProcessInput_t)(g_exe + SH_RVA_PROCESSINPUT);
    if (!redirect_call(SH_RVA_PROCESSINPUT_CALL, expect, (void *)hk_process_input, "ProcessInput call"))
        return 0;
    log_line("hooked ProcessInput call at %08X (exe base %08X)", (int)(g_exe + SH_RVA_PROCESSINPUT_CALL), (int)g_exe, 0, 0);
    if (hook_vtable_slot(SH_RVA_MUX_VT_INPUTKEY, SH_MUX_INPUTKEY_ORIG, (void *)hk_mux_key, (void **)&g_orig_mux_key) &&
        hook_vtable_slot(SH_RVA_MUX_VT_INPUTAXIS, SH_MUX_INPUTAXIS_ORIG, (void *)hk_mux_axis, (void **)&g_orig_mux_axis))
        log_line("InputMux diagnostics hooked", 0, 0, 0, 0);
    /* last-used device tracking (real keyboard/mouse events): both the glyphs and the stick
     * camera follow it, so it is needed whenever either is on */
    if (cfg.glyphs || cfg.stick_camera) {
        int a = hook_vtable_slot(SH_RVA_VPC_VT_INPUTKEY, SH_VPC_INPUTKEY_ORIG, (void *)hk_vpc_key, (void **)&g_orig_vpc_key);
        int b = hook_vtable_slot(SH_RVA_VPC_VT_INPUTAXIS, SH_VPC_INPUTAXIS_ORIG, (void *)hk_vpc_axis, (void **)&g_orig_vpc_axis);
        log_line("device tracking hooks %s", (int)(a && b ? "installed" : "INCOMPLETE"), 0, 0, 0);
    }
    if (cfg.glyphs) install_glyph_hooks();
    if (cfg.trace_screens) install_screen_tracer();
    if (cfg.stick_camera) {
        static const BYTE reticle_call[5] = SH_RETICLE_MOUSE_CALL_BYTES;
        void *dummy;
        int a = hook_vtable_slot(SH_RVA_WOOENGINEINFO_VT_MOUSECAM, SH_RVA_MOUSE_CAMERA_STUB, (void *)hk_use_mouse_camera, &dummy);
        int b = hook_vtable_slot(SH_RVA_SHENGINEINFO_VT_MOUSECAM, SH_RVA_MOUSE_CAMERA_STUB, (void *)hk_use_mouse_camera, &dummy);
        log_line("stick camera hook %s (mode %d)", (int)(a && b ? "installed" : "INCOMPLETE"), cfg.stick_camera, 0, 0);
        a = redirect_call(SH_RVA_RETICLE_MOUSE_CALL, reticle_call, (void *)hk_reticle_mouse_pos, "standoff reticle call");
        log_line("standoff reticle hook %s", (int)(a ? "installed" : "FAILED"), 0, 0, 0);
    }
    return 1;
}

BOOL WINAPI DllMain(HMODULE mod, DWORD reason, void *reserved)
{
    (void)reserved;
    if (reason == 1 /* DLL_PROCESS_ATTACH */) {
        char logpath[300];
        int i, slash = 0;

        DisableThreadLibraryCalls(mod);
        GetModuleFileNameA(mod, g_dir, sizeof(g_dir) - 16);
        for (i = 0; g_dir[i]; i++) if (g_dir[i] == '\\' || g_dir[i] == '/') slash = i + 1;
        g_dir[slash] = 0;
        load_config();
        if (cfg.log) {
            path_in_dir(logpath, "shpad.log");
            g_log = CreateFileA(logpath, 0x40000000 /* GENERIC_WRITE */, 1 /* FILE_SHARE_READ */, 0,
                                2 /* CREATE_ALWAYS */, 0x80, 0);
        }
        log_line("shpad loaded (enabled=%d pad=%d controller_id=%d)", cfg.enabled, cfg.pad, cfg.controller_id, 0);
        if (cfg.enabled) install_hook();
    }
    return 1;
}
