# Initial provisioning only: never blindly replace a refresh session.
_INSTALL = """
if redis.call('EXISTS', KEYS[1], KEYS[2], KEYS[3]) ~= 0 then return 0 end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[4])
redis.call('SET', KEYS[3], '1', 'EX', math.max(tonumber(ARGV[3]), tonumber(ARGV[4])))
return 1
"""
