(function __rspack_universal_module_definition(root, factory) {

      if(typeof exports === 'object' && typeof module === 'object') {
          module.exports = factory();
      }else if(typeof define === 'function' && define.amd) {
          
          define([], factory);

          } else if(typeof exports === 'object'){

          
      exports["secure-message-bus"] = factory();

      } else {

          
      root["secure-message-bus"] = factory();
      }

      })(self, function() {
          return (function() {
"use strict";
// The require scope
var __webpack_require__ = {};

// webpack/runtime/define_property_getters
!function() {
__webpack_require__.d = function(exports, getters, values) {
	var define = function(defs, kind) {
		for(var key in defs) {
			if(__webpack_require__.o(defs, key) && !__webpack_require__.o(exports, key)) {
				var descriptor = { enumerable: true };
				descriptor[kind] = defs[key];
				Object.defineProperty(exports, key, descriptor);
			}
		}
	};
	define(getters, "get");
	define(values, "value");
};
}();
// webpack/runtime/has_own_property
!function() {
__webpack_require__.o = function(obj, prop) { return Object.prototype.hasOwnProperty.call(obj, prop); }
}();
var __webpack_exports__ = {};

// EXPORTS
__webpack_require__.d(__webpack_exports__, {
  "default": function() { return /* binding */ secure_message_bus; }
});

;// CONCATENATED MODULE: ../../libs/secure-message-bus/src/createMessageBus.ts
const JOTFORM_DOMAINS = [
    'jotform.com',
    'jotform.us',
    'jotform.ca',
    'jotformeu.com',
    'jotformpro.com',
    'jotform.me',
    'myjotform.com',
    'jotformz.com',
    'jotform.co',
    'jotform.net',
    'jotform2.com',
    'jotfor.ms',
    'jot-form.com',
    'jotformform.com',
    'jotformforms.com',
    'jotform.pro',
    'jotform.com.tr',
    'jotform.dev',
    'jform.co.kr',
    'formresponse.com',
    'jotformsign.com',
    'jotform.ooo',
    'jotform.ai',
    'jotform.io'
];
function warnInDev(message, ...args) {
    var _globalThis_process_env, _globalThis_process;
    const nodeEnv = (_globalThis_process = globalThis.process) === null || _globalThis_process === void 0 ? void 0 : (_globalThis_process_env = _globalThis_process.env) === null || _globalThis_process_env === void 0 ? void 0 : _globalThis_process_env.NODE_ENV;
    if (nodeEnv !== 'production') {
        // eslint-disable-next-line no-console
        console.warn(message, ...args);
    }
}
function normalizeMode(mode) {
    if (mode === 'observe') {
        return 'observe';
    }
    return 'enforce';
}
function isJotformURL(url) {
    if (!url) {
        return false;
    }
    const [, hostname] = url.trim().match(/^https?:\/\/(?:[^/?#@\s]*@)?([^/?#:\s]+)(?::[0-9]+)?(?:[/?#]|$)/i) || [];
    const normalizedHostname = hostname === null || hostname === void 0 ? void 0 : hostname.toLowerCase().replace(/\.$/, '');
    if (!normalizedHostname || normalizedHostname.split('.').some((part)=>!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(part))) {
        return false;
    }
    return JOTFORM_DOMAINS.some((domain)=>normalizedHostname === domain || normalizedHostname.endsWith(`.${domain}`));
}
function getEventType(event) {
    var _ref;
    var _event_data;
    const eventType = (_ref = (_event_data = event.data) === null || _event_data === void 0 ? void 0 : _event_data.type) !== null && _ref !== void 0 ? _ref : event.data;
    return typeof eventType === 'string' ? eventType : null;
}
function getEventAction(event) {
    var _event_data;
    return typeof ((_event_data = event.data) === null || _event_data === void 0 ? void 0 : _event_data.action) === 'string' ? event.data.action : null;
}
function getEnvelopeSource(event) {
    var _ref;
    var _event_data, _event_data_message, _event_data1;
    const source = (_ref = (_event_data = event.data) === null || _event_data === void 0 ? void 0 : _event_data.source) !== null && _ref !== void 0 ? _ref : (_event_data1 = event.data) === null || _event_data1 === void 0 ? void 0 : (_event_data_message = _event_data1.message) === null || _event_data_message === void 0 ? void 0 : _event_data_message.source;
    return typeof source === 'string' ? source : null;
}
function getPayloadKeys(event) {
    var _event_data;
    const payload = (_event_data = event.data) === null || _event_data === void 0 ? void 0 : _event_data.payload;
    if (payload == null || typeof payload !== 'object' || Array.isArray(payload)) {
        return [];
    }
    return Object.keys(payload).slice(0, 20);
}
function getPayloadSize(event) {
    try {
        var _ref;
        var _JSON_stringify;
        return (_ref = (_JSON_stringify = JSON.stringify(event.data)) === null || _JSON_stringify === void 0 ? void 0 : _JSON_stringify.length) !== null && _ref !== void 0 ? _ref : 0;
    } catch (unused) {
        return 0;
    }
}
function buildSourceHints(event, sources) {
    const matchedAllowedSourceIndex = Array.isArray(sources) ? sources.findIndex((source)=>source === event.source) : -1;
    return {
        isWindow: event.source === window,
        isParent: event.source === window.parent,
        isOpener: event.source === window.opener,
        matchedAllowedSourceIndex: matchedAllowedSourceIndex >= 0 ? matchedAllowedSourceIndex : null,
        hasSource: Boolean(event.source),
        allowedSourceCount: Array.isArray(sources) ? sources.length : 0
    };
}
function buildAuditPayload({ busId, event, validation }) {
    var _event_origin;
    return {
        title: 'POST_MESSAGE_ORIGIN_SOURCE_VALIDATION_LOG',
        log: {
            busId,
            windowLocationPathname: window.location.pathname,
            windowLocationOrigin: window.location.origin,
            eventOrigin: (_event_origin = event.origin) !== null && _event_origin !== void 0 ? _event_origin : null,
            messageType: getEventType(event),
            messageAction: getEventAction(event),
            envelopeSource: getEnvelopeSource(event),
            payloadKeys: getPayloadKeys(event),
            payloadSize: getPayloadSize(event),
            expectedOrigins: validation.origins,
            hasAllowedSources: Array.isArray(validation.sources),
            expectedSourceCount: Array.isArray(validation.sources) ? validation.sources.length : 0,
            acceptedByOrigin: validation.originAllowed,
            acceptedBySource: validation.sourceAllowed,
            sourceHints: buildSourceHints(event, validation.sources),
            timestamp: Date.now()
        }
    };
}
function sendAuditLog(endpoint, payload) {
    if (typeof fetch !== 'function') {
        warnInDev('[SecureMessageBus] fetch is not available, audit log could not be sent.');
        return;
    }
    fetch(endpoint, {
        method: 'POST',
        credentials: 'same-origin',
        keepalive: true,
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify(payload)
    }).catch(()=>{});
}
function createMessageBus({ allowedOrigins, allowedSources, allowWildcardTargetOrigin = false, mode = 'enforce', busId = null, debugAudit = null } = {}) {
    var _ref;
    const resolveOrigins = ()=>{
        return typeof allowedOrigins === 'function' ? allowedOrigins() : allowedOrigins !== null && allowedOrigins !== void 0 ? allowedOrigins : [
            window.location.origin
        ];
    };
    const resolveSources = ()=>{
        const nextSources = typeof allowedSources === 'function' ? allowedSources() : allowedSources;
        if (nextSources == null) {
            return null;
        }
        return nextSources.filter((source)=>source != null);
    };
    const resolvedMode = normalizeMode(mode);
    const resolvedDebugAudit = debugAudit;
    const auditConfig = {
        enabled: (resolvedDebugAudit === null || resolvedDebugAudit === void 0 ? void 0 : resolvedDebugAudit.enabled) != null ? Boolean(resolvedDebugAudit.enabled) : resolvedMode === 'observe',
        endpoint: (_ref = resolvedDebugAudit === null || resolvedDebugAudit === void 0 ? void 0 : resolvedDebugAudit.endpoint) !== null && _ref !== void 0 ? _ref : '/API/send-from-frontend-logs',
        shouldAudit: typeof (resolvedDebugAudit === null || resolvedDebugAudit === void 0 ? void 0 : resolvedDebugAudit.shouldAudit) === 'function' ? resolvedDebugAudit.shouldAudit : null
    };
    const typeHandlers = new Map();
    const rawHandlers = new Set();
    function validateEvent(event) {
        const origins = resolveOrigins();
        const sources = resolveSources();
        let originAllowed = Array.isArray(origins) && origins.includes(event.origin);
        if (!originAllowed && isJotformURL(event.origin)) {
            originAllowed = true;
        }
        let sourceAllowed = true;
        if (sources != null) {
            sourceAllowed = Array.isArray(sources) && sources.some((source)=>source === event.source);
        }
        return {
            origins,
            sources,
            originAllowed,
            sourceAllowed,
            allowed: originAllowed && sourceAllowed
        };
    }
    function hasRegisteredTypeHandler(type) {
        if (typeof type !== 'string') {
            return false;
        }
        const handlers = typeHandlers.get(type);
        return Boolean(handlers === null || handlers === void 0 ? void 0 : handlers.length);
    }
    function shouldAuditInvalidEvent(event, validation, type) {
        if (!auditConfig.enabled || validation.allowed) {
            return false;
        }
        if (auditConfig.shouldAudit) {
            return auditConfig.shouldAudit(event, validation);
        }
        return hasRegisteredTypeHandler(type);
    }
    function auditInvalidEvent(event, validation, type) {
        if (!shouldAuditInvalidEvent(event, validation, type)) {
            return;
        }
        sendAuditLog(auditConfig.endpoint, buildAuditPayload({
            busId,
            event,
            validation
        }));
    }
    function dispatch(event) {
        const validation = validateEvent(event);
        const type = getEventType(event);
        auditInvalidEvent(event, validation, type);
        if (resolvedMode === 'enforce' && !validation.allowed) {
            if (auditConfig.enabled) {
                warnInDev('[SecureMessageBus] Refused to dispatch a message with invalid origin or source.', event);
            }
            return;
        }
        rawHandlers.forEach((fn)=>fn(event));
        if (typeof type !== 'string') return;
        const handlers = typeHandlers.get(type);
        if (!handlers) return;
        handlers.forEach((fn)=>fn(event.data, event));
    }
    window.addEventListener('message', dispatch);
    return {
        on (type, handler) {
            const handlers = typeHandlers.get(type) || [];
            handlers.push(handler);
            typeHandlers.set(type, handlers);
            return ()=>{
                const nextHandlers = (typeHandlers.get(type) || []).filter((fn)=>fn !== handler);
                if (nextHandlers.length === 0) {
                    typeHandlers.delete(type);
                    return;
                }
                typeHandlers.set(type, nextHandlers);
            };
        },
        onRaw (handler) {
            rawHandlers.add(handler);
            return ()=>{
                rawHandlers.delete(handler);
            };
        },
        send (targetWindow, message, targetOrigin) {
            if (!targetWindow) {
                warnInDev('[SecureMessageBus] send() called with a null target window.');
                return false;
            }
            const resolvedTargetOrigin = targetOrigin !== null && targetOrigin !== void 0 ? targetOrigin : window.location.origin;
            if (resolvedTargetOrigin === '*' && !allowWildcardTargetOrigin) {
                warnInDev('[SecureMessageBus] Refused to send a message with wildcard targetOrigin. Pass allowWildcardTargetOrigin: true to opt in.');
                return false;
            }
            targetWindow.postMessage(message, resolvedTargetOrigin);
            return true;
        },
        destroy () {
            window.removeEventListener('message', dispatch);
            typeHandlers.clear();
            rawHandlers.clear();
        }
    };
}


;// CONCATENATED MODULE: ./src/secure-message-bus.js

const secureMessageBus = {
    createMessageBus: createMessageBus
};
if (typeof window !== 'undefined') {
    window.JotFormSecureMessageBus = secureMessageBus;
}
/* export default */ var secure_message_bus = (secureMessageBus);

__webpack_exports__ = __webpack_exports__["default"];return __webpack_exports__;
})()

});