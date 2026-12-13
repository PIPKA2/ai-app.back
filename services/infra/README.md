# Infrastructure processes

Reserved for independently launched dispatcher, scheduler, outbox, media and analytics roles. Transactional roles must use the API/core application contracts and preserve the single PostgreSQL transaction boundary; do not copy business rules into these processes. No runtime processes in this directory yet.
