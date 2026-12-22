#!/usr/bin/env bash
# Coleta fixtures NVIDIA para os testes do Game Profile Manager (v2.1, fase 0).
# Só leitura, sem root. Grava em ./nvidia-fixtures-<data>/ (ou no diretório dado como $1).
# Revise os arquivos antes de enviar: o repositório é público.
#
# Uso: scripts/collect-nvidia.sh [diretorio-de-saida]
# Dica: rode com a GPU ociosa e de novo com um jogo aberto, usando diretórios diferentes:
#   scripts/collect-nvidia.sh nvidia-fixtures-ocioso
#   scripts/collect-nvidia.sh nvidia-fixtures-jogo

set -u
OUT="${1:-./nvidia-fixtures-$(date +%Y-%m-%d)}"
mkdir -p "$OUT"

# cap <arquivo> <comando shell>: grava stdout+stderr; erro não aborta.
cap() {
    local file="$1"; shift
    {
        bash -c "$*" 2>&1
        local rc=$?
        [ "$rc" -ne 0 ] && echo "[coleta] comando terminou com código $rc: $*"
    } > "$OUT/$file"
}

# --- campos do nvidia-smi (seção 2.2 do plano) ---
BASE_FIELDS=(index name driver_version pci.bus_id pstate utilization.gpu utilization.memory
    clocks.gr clocks.mem clocks.max.gr clocks.max.mem memory.used memory.total
    temperature.gpu power.draw power.limit enforced.power.limit power.default_limit
    power.min_limit power.max_limit clocks.default_applications.graphics fan.speed)

# Ordem dos arquivos: smi_help_query.txt primeiro, pois define os campos usados nas consultas.
cap smi_help_query.txt 'nvidia-smi --help-query-gpu'

# Campo de motivos de throttle: nome novo (drivers recentes) ou antigo, conforme o help.
if grep -qF '"clocks_event_reasons.active"' "$OUT/smi_help_query.txt"; then
    THROTTLE=clocks_event_reasons.active
elif grep -qF '"clocks_throttle_reasons.active"' "$OUT/smi_help_query.txt"; then
    THROTTLE=clocks_throttle_reasons.active
else
    THROTTLE=""
fi

FIELDS=()
SKIPPED=()
for f in "${BASE_FIELDS[@]}" ${THROTTLE:+"$THROTTLE"}; do
    # Help inválido (nvidia-smi ausente/erro) não permite filtrar: mantém todos.
    if ! grep -qF '"index"' "$OUT/smi_help_query.txt" || grep -qF "\"$f\"" "$OUT/smi_help_query.txt"; then
        FIELDS+=("$f")
    else
        SKIPPED+=("$f")
    fi
done
FIELDS_CSV="$(IFS=,; echo "${FIELDS[*]}")"
{
    echo "campos: $FIELDS_CSV"
    echo "campo de throttle escolhido: ${THROTTLE:-nenhum}"
    echo "campos ausentes no help (removidos): ${SKIPPED[*]:-nenhum}"
} > "$OUT/fields_used.txt"

# --- sistema ---
cap os.txt 'cat /etc/os-release; echo; uname -r; echo; echo "$XDG_SESSION_TYPE $XDG_CURRENT_DESKTOP"; echo; gnome-shell --version'
cap lspci.txt "lspci -nn | grep -Ei 'vga|3d|display'"

# --- DRM ---
{
    for c in /sys/class/drm/card[0-9]*; do
        case "$c" in *-*) continue ;; esac   # pula conectores (card0-eDP-1 etc.)
        [ -e "$c/device" ] || continue
        echo "$(basename "$c") vendor=$(cat "$c/device/vendor" 2>&1) device=$(cat "$c/device/device" 2>&1)" \
             "driver=$(readlink "$c/device/driver" 2>&1) pci_bus=$(basename "$(readlink -f "$c/device")")"
    done
} > "$OUT/drm.txt" 2>&1

cap proc_driver_version.txt 'cat /proc/driver/nvidia/version'
cap modeset.txt 'for f in modeset fbdev; do echo -n "$f: "; cat /sys/module/nvidia_drm/parameters/$f; done'

# --- runtime PM da(s) GPU(s) NVIDIA (vendor 0x10de) ---
{
    found=0
    for d in /sys/bus/pci/devices/*; do
        [ "$(cat "$d/vendor" 2>/dev/null)" = "0x10de" ] || continue
        # só VGA/3D controller (classe 0x03xxxx); ignora o áudio HDMI (0x0403)
        case "$(cat "$d/class" 2>/dev/null)" in 0x03*) ;; *) continue ;; esac
        found=1
        echo "== $(basename "$d")"
        echo "runtime_status: $(cat "$d/power/runtime_status" 2>&1)"
        echo "control: $(cat "$d/power/control" 2>&1)"
    done
    [ "$found" -eq 0 ] && echo "nenhuma GPU NVIDIA encontrada em /sys/bus/pci/devices"
} > "$OUT/runtime_pm.txt" 2>&1

# --- nvidia-smi ---
if [ -n "$FIELDS_CSV" ]; then
    {
        for i in 1 2 3; do
            nvidia-smi --query-gpu="$FIELDS_CSV" --format=csv,noheader,nounits 2>&1
            [ "$i" -lt 3 ] && sleep 1
        done
    } > "$OUT/smi_query.csv"
    cap smi_query_header.csv "nvidia-smi --query-gpu='$FIELDS_CSV' --format=csv"
    cap smi_loop.csv "timeout 3 nvidia-smi --query-gpu='$FIELDS_CSV' --format=csv,noheader,nounits -lms 250"
else
    echo "[coleta] sem lista de campos (nvidia-smi ausente ou help vazio)" | tee "$OUT/smi_query.csv" \
        "$OUT/smi_query_header.csv" "$OUT/smi_loop.csv" > /dev/null
fi
cap smi_q_power_clock.txt 'nvidia-smi -q -d POWER,CLOCK,PERFORMANCE,TEMPERATURE'
cap supported_clocks.csv 'nvidia-smi --query-supported-clocks=mem,gr --format=csv,noheader,nounits'

# --- nvidia-settings (falha em Wayland; a mensagem de erro também é fixture) ---
cap nvsettings_gpus.txt 'nvidia-settings -q gpus'
cap nvsettings_screens.txt 'nvidia-settings -q screens'
cap nvsettings_powermizer.txt "nvidia-settings -q '[gpu:0]/GpuPowerMizerMode'"

cap prime.txt 'prime-select query'
cap vulkaninfo_summary.txt 'vulkaninfo --summary'

# --- privacidade ---
H="$(hostname)"
for f in "$OUT"/*; do
    sed -i -E \
        -e "s/${H//./\\.}/HOST/g" \
        -e '/deviceUUID/d' -e '/driverUUID/d' -e '/Serial Number/d' -e '/GPU UUID/d' -e '/Board Part Number/d' \
        -e '/^[[:space:]]*(GPU-|MIG-)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}[[:space:]]*$/d' \
        "$f"
done

echo
echo "Fixtures gravadas em: $(cd "$OUT" && pwd)"
echo "Sessão: ${XDG_SESSION_TYPE:-?}. Campos consultados: veja fields_used.txt"
echo
echo "REVISE os arquivos antes de enviar (o repositório é público):"
echo "  - procure por nome de usuário, hostname, UUID, serial, caminhos pessoais;"
echo "  - vulkaninfo_summary.txt e smi_q_* (linhas com UUID já são removidas, confira mesmo assim)."
