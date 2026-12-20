<?php
declare(strict_types=1);
namespace Tensekai\Adapters\Laravel;

/** Internal native registration capability, never inferred from HTTP input. */
final class NativeRegistration
{
    public static function hooks(): ?array
    {
        $mode = getenv('TENSEKAI_RUNTIME_MODE', true);
        if ($mode === 'classic') return null;
        $hooks = null;
        foreach ([['tensekai_once','tensekai_request'], ['phrunner_run_once','phrunner_on_request']] as $pair) {
            foreach ($pair as $hook) {
                if (!function_exists($hook) || !(new \ReflectionFunction($hook))->isInternal()) continue 2;
            }
            $hooks = $pair;
            break;
        }
        if ($hooks === null) return null;
        if ($mode === 'isekai') return $hooks;
        foreach (['tensekai_native_registration', 'tensekai_classic_discovery'] as $probe) {
            if (function_exists($probe) && (new \ReflectionFunction($probe))->isInternal() && $probe()) return $hooks;
        }
        return null;
    }
}
