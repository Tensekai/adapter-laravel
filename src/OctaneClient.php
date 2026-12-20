<?php
declare(strict_types=1);

namespace Tensekai\Adapters\Laravel;

use Illuminate\Foundation\Application;
use Illuminate\Http\Request;
use Laravel\Octane\Contracts\Client;
use Laravel\Octane\OctaneResponse;
use Laravel\Octane\RequestContext;

// Adapt only transport. Upstream Worker owns Laravel's request lifecycle.
/** @internal */
final class OctaneClient implements Client
{
    public function marshalRequest(RequestContext $context): array
    {
        $request = $context->data['request'] ?? null;
        if (!$request instanceof Request) {
            throw new \LogicException('An Illuminate request is required');
        }
        unset($context->data['request']);
        return [$request, $context];
    }

    public function respond(RequestContext $context, OctaneResponse $response): void
    {
        if ($response->response instanceof \Symfony\Component\HttpFoundation\StreamedResponse ||
            $response->response instanceof \Symfony\Component\HttpFoundation\BinaryFileResponse) {
            throw new \RuntimeException('Only buffered Octane responses are supported');
        }
        $body = $response->response->getContent();
        if (!is_string($body)) {
            throw new \RuntimeException('Streaming unsupported by Isekai');
        }
        $headers = [];
        foreach ($response->response->headers->all() as $name => $values) {
            foreach ($values as $value) {
                $headers[] = [$name, $value];
            }
        }
        $context->data['result'] = [
            $response->response->getStatusCode(),
            $headers,
            ($response->outputBuffer ?? '').$body,
        ];
    }

    public function error(\Throwable $e, Application $app, Request $request, RequestContext $context): void
    {
        $context->data['error'] = $e;
    }
}
