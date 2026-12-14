"""Atomic Redis operations; scripts execute only on Redis Auth."""

# Initial provisioning only: never blindly replace a refresh session.
INSTALL_PROVIDER_SESSION = """
if redis.call('EXISTS', KEYS[1], KEYS[2], KEYS[3]) ~= 0 then return 0 end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[4])
redis.call('SET', KEYS[3], '1', 'EX', math.max(tonumber(ARGV[3]), tonumber(ARGV[4])))
return 1
"""


# Standalone Redis: atomic multi-key scripts. Absolute session TTL never extends.
USER_SESSION_CREATE = """
local prefix, sid, uid, version, access, refresh = unpack(ARGV, 1, 6)
local session = prefix .. 'session:' .. sid
local ak, rk = prefix .. 'access:' .. access, prefix .. 'refresh:' .. refresh
if redis.call('EXISTS', session, ak, rk, prefix .. 'consumed:' .. refresh) ~= 0 then
    return 0
end
redis.call('HSET', session, 'uid', uid, 'version', version, 'access', access, 'refresh', refresh)
redis.call('EXPIRE', session, ARGV[9])
redis.call('SET', ak, sid, 'EX', ARGV[7])
redis.call('SET', rk, sid, 'EX', ARGV[8])
return 1
"""

USER_SESSION_ACCESS = """
local prefix, digest = ARGV[1], ARGV[2]
local sid = redis.call('GET', prefix .. 'access:' .. digest)
if not sid then return {} end
local session = prefix .. 'session:' .. sid
local data = redis.call('HMGET', session, 'uid', 'version', 'access')
if not data[1] or data[3] ~= digest then return {} end
return {data[1], sid, data[2]}
"""

# A replay revokes the whole token family, including a concurrently issued pair.
USER_SESSION_ROTATE = """
local prefix, old, access, refresh = unpack(ARGV, 1, 4)
local function revoke(sid)
    local session = prefix .. 'session:' .. sid
    local data = redis.call('HMGET', session, 'access', 'refresh')
    if data[1] then redis.call('DEL', prefix .. 'access:' .. data[1]) end
    if data[2] then redis.call('DEL', prefix .. 'refresh:' .. data[2]) end
    redis.call('DEL', session)
end
local replay = redis.call('GET', prefix .. 'consumed:' .. old)
if replay then revoke(replay); return {} end
local oldkey = prefix .. 'refresh:' .. old
local sid = redis.call('GET', oldkey)
if not sid then return {} end
local session = prefix .. 'session:' .. sid
local data = redis.call('HMGET', session, 'uid', 'version', 'access', 'refresh')
local remaining = redis.call('TTL', session)
if not data[1] or data[4] ~= old or remaining <= 0 then return {} end
local ak, rk = prefix .. 'access:' .. access, prefix .. 'refresh:' .. refresh
if redis.call('EXISTS', ak, rk, prefix .. 'consumed:' .. refresh) ~= 0 then return {} end
local at = math.min(tonumber(ARGV[5]), remaining)
local rt = math.min(tonumber(ARGV[6]), remaining)
redis.call('SET', prefix .. 'consumed:' .. old, sid, 'EX', remaining)
redis.call('DEL', oldkey, prefix .. 'access:' .. data[3])
redis.call('HSET', session, 'access', access, 'refresh', refresh)
redis.call('SET', ak, sid, 'EX', at)
redis.call('SET', rk, sid, 'EX', rt)
return {data[1], sid, data[2], at, rt}
"""

USER_SESSION_REVOKE = """
local prefix, sid = ARGV[1], ARGV[2]
local session = prefix .. 'session:' .. sid
local data = redis.call('HMGET', session, 'access', 'refresh')
if data[1] then redis.call('DEL', prefix .. 'access:' .. data[1]) end
if data[2] then redis.call('DEL', prefix .. 'refresh:' .. data[2]) end
return redis.call('DEL', session)
"""

USER_SESSION_RATE = """
for i = 1, #KEYS do
    local count = tonumber(redis.call('GET', KEYS[i]) or '0')
    if count >= tonumber(ARGV[i]) then return 0 end
end
for i = 1, #KEYS do
    local count = redis.call('INCR', KEYS[i])
    if count == 1 then redis.call('EXPIRE', KEYS[i], ARGV[#KEYS + 1]) end
end
return 1
"""


# All mutations are fenced by the authenticated service identity. Heartbeat never
# creates a missing key and draining cannot be reversed on the same instance.
REGISTRY_REGISTER = """
local new = cjson.decode(ARGV[1])
local raw = redis.call('GET', KEYS[1])
if raw then
    local old = cjson.decode(raw)
    if old.service_id ~= new.service_id or (old.auth_version or 1) ~= new.auth_version
       or old.manifest_digest ~= new.manifest_digest
       or old.adapter_version ~= new.adapter_version or old.draining then
        return -1
    end
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return 1
"""

REGISTRY_HEARTBEAT = """
local raw = redis.call('GET', KEYS[1])
if not raw then return 0 end
local old = cjson.decode(raw)
if old.service_id ~= ARGV[1] or (old.auth_version or 1) ~= tonumber(ARGV[5]) then return -1 end
if old.draining and ARGV[3] ~= '1' then return -1 end
old.draining = ARGV[3] == '1'
old.ready = ARGV[2] == '1' and not old.draining
local value = cjson.encode(old)
redis.call('SET', KEYS[1], value, 'EX', ARGV[4])
return value
"""

REGISTRY_UNREGISTER = """
local raw = redis.call('GET', KEYS[1])
if not raw then return 0 end
local old = cjson.decode(raw)
if old.service_id ~= ARGV[1] or (old.auth_version or 1) ~= tonumber(ARGV[2]) then return -1 end
redis.call('DEL', KEYS[1])
return 1
"""


# Consume the old pair BEFORE upstream refresh. An ambiguous outcome leaves
# a persistent blocked marker; lease expiry must never authorize a replay.
PROVIDER_REFRESH_TAKE = """
if redis.call('GET', KEYS[3]) ~= '1' then return {} end
local refresh = redis.call('GET', KEYS[2])
if not refresh then return {} end
if not redis.call('SET', KEYS[4], ARGV[1], 'NX', 'EX', ARGV[2]) then return {} end
redis.call('SET', KEYS[3], 'blocked:' .. ARGV[1])
redis.call('DEL', KEYS[1], KEYS[2])
return {refresh}
"""

PROVIDER_REFRESH_COMMIT = """
if redis.call('GET', KEYS[3]) ~= 'blocked:' .. ARGV[1]
   or redis.call('GET', KEYS[4]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[4])
redis.call('SET', KEYS[2], ARGV[3], 'EX', ARGV[5])
redis.call('SET', KEYS[3], '1', 'EX', math.max(tonumber(ARGV[4]), tonumber(ARGV[5])))
redis.call('DEL', KEYS[4])
return 1
"""


# A revoked scope cannot be reinstalled or committed by an old refresh owner.
PROVIDER_SESSION_REVOKE = """
redis.call('SET', KEYS[3], 'revoked')
redis.call('DEL', KEYS[1], KEYS[2], KEYS[4])
return 1
"""
