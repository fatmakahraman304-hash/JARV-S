"""Opt-in NVIDIA power-limit control with temperature hysteresis."""
import subprocess
import time


def gpu_limits(index):
    result = subprocess.run(['nvidia-smi', '-i', str(index), '--query-gpu=temperature.gpu,power.limit,power.min_limit,power.max_limit', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'NVIDIA ölçümü alınamadı')
    values = result.stdout.strip().split(',')
    if len(values) != 4:
        raise ValueError('NVIDIA güç sınırı verisi alınamadı')
    return [float(value.strip()) for value in values]


def desired_power(temperature, current, minimum, maximum, config):
    target = float(config.get('temperature', 65))
    configured_maximum = min(max(float(config.get('watts', maximum)), minimum), maximum)
    if temperature >= target:
        return max(minimum, min(current - 10, configured_maximum))
    if temperature <= target - 5:
        return min(current + 10, configured_maximum)
    return min(current, configured_maximum)


def apply_power(index, watts):
    result = subprocess.run(['nvidia-smi', '-i', str(index), '--power-limit', str(round(watts))], capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'Güç sınırı uygulanamadı. Yönetici yetkisi ve destekleyen GPU gerekir.')
    return result.stdout.strip()


def thermal_tick(store):
    config = store.setting('thermal', {})
    if not config.get('enabled'):
        return
    index = int(config.get('gpu', 0))
    temperature, current, minimum, maximum = gpu_limits(index)
    watts = desired_power(temperature, current, minimum, maximum, config)
    result = {'temperature': temperature, 'watts': current, 'updated': time.time()}
    if abs(watts - current) >= 1:
        result['message'] = apply_power(index, watts)
        result['watts'] = watts
    store.set_setting('thermal_status', result)
