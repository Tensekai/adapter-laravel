<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Contracts\Http\Kernel;
use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Facade;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\StreamedResponse;

final class Laravel
{
    /**
     * One-call front-controller integration. The engine, not the adapter,
     * must qualify the deployment and select the Isekai worker beforehand.
     */
    public static function serve(callable $factory): bool
    {
        if (getenv('TENSEKAI_RUNTIME_MODE', true) !== 'isekai') {
            return false;
        }
        foreach (['tensekai_once', 'tensekai_request'] as $hook) {
            if (!function_exists($hook) || !(new \ReflectionFunction($hook))->isInternal()) {
                return false;
            }
        }

        [$app, $kernel] = \tensekai_once(static function () use ($factory): array {
            $app = $factory();
            if (!$app instanceof Application) {
                throw new \UnexpectedValueException('Expected a Laravel application from bootstrap');
            }
            Application::setInstance($app);
            Facade::clearResolvedInstances();
            Facade::setFacadeApplication($app);
            $app->instance('request', Request::create('http://localhost/'));
            $kernel = $app->make(Kernel::class);
            $kernel->bootstrap();
            return [$app, $kernel];
        });

        \tensekai_request(static function () use ($app, $kernel): void {
            self::handle($app, $kernel);
        }, true);
        return true;
    }

    private static function handle(Application $app, Kernel $kernel): void
    {
        // The gateway supplies the request through the native SAPI. Do not
        // read deployment configuration or decode request parameters again.
        $request = Request::capture();
        if (str_starts_with(strtolower((string) $request->headers->get('Content-Type')), 'multipart/')
            || session_status() === PHP_SESSION_ACTIVE || headers_sent()) {
            throw new \RuntimeException('Request requires the Classic lifecycle');
        }

        $initialHeaders = headers_list();
        $level = ob_get_level();
        ob_start();
        try {
            $response = $kernel->handle($request);
            $kernel->terminate($request, $response);
            if ($response instanceof StreamedResponse || $response instanceof BinaryFileResponse
                || $request->hasSession() || session_status() === PHP_SESSION_ACTIVE) {
                throw new \RuntimeException('Response requires the Classic lifecycle');
            }
            $response->prepare($request);
            $body = $response->getContent();
            if (!is_string($body) || ob_get_level() !== $level + 1
                || ob_get_length() !== 0 || headers_list() !== $initialHeaders || headers_sent()) {
                throw new \RuntimeException('Only buffered Laravel responses are supported');
            }
        } finally {
            try {
                self::releaseDatabase($app);
                if (isset($body) && (ob_get_level() !== $level + 1 || ob_get_length() !== 0
                    || headers_list() !== $initialHeaders || headers_sent())) {
                    throw new \RuntimeException('Unexpected output during Laravel cleanup');
                }
            } finally {
                while (ob_get_level() > $level) {
                    if (!ob_end_clean()) {
                        throw new \RuntimeException('Non-removable Laravel output buffer');
                    }
                }
            }
        }
        // Never fall back to Classic once a callback has begun. The engine
        // owns verification, rollback and retirement of a failed worker.
        $response->sendHeaders();
        echo $body;
    }

    /** Release all materialized PDOs without resolving lazy connections. */
    private static function releaseDatabase(Application $app): void
    {
        if (!$app->resolved('db')) return;
        $failure = null;
        foreach ($app->make('db')->getConnections() as $db) {
            $write = $read = $direct = null;
            try {
                // Preserve Laravel's nested rollback events and callbacks.
                while (($level = $db->transactionLevel()) > 0) {
                    $db->rollBack();
                    if ($db->transactionLevel() >= $level) {
                        throw new \RuntimeException('Database rollback made no progress');
                    }
                }
                // Raw getters deliberately do not instantiate lazy PDOs.
                // Laravel 13 also has a separate direct connection.
                $write = $db->getRawPdo();
                $read = $db->getRawReadPdo();
                $direct = method_exists($db, 'getRawDirectPdo') ? $db->getRawDirectPdo() : null;
                if ($write instanceof \PDO && $write->inTransaction()) $write->rollBack();
                if ($read instanceof \PDO && $read !== $write && $read->inTransaction()) $read->rollBack();
                if ($direct instanceof \PDO && $direct !== $write && $direct !== $read && $direct->inTransaction()) $direct->rollBack();
                $db->flushQueryLog();
                $db->forgetRecordModificationState();
            } catch (\Throwable $e) {
                $failure ??= $e;
            } finally {
                // A failed cleanup on one connection must not prevent release
                // of other connections. The native boundary recycles on error.
                try { $db->disconnect(); }
                catch (\Throwable $e) { $failure ??= $e; }
                unset($write, $read, $direct);
            }
        }
        if ($failure !== null) throw $failure;
    }

}
