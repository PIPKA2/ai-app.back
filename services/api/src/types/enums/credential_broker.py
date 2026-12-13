from enum import StrEnum


class CredentialPhase(StrEnum):
    SUBMIT = 'submit'
    POLL = 'poll'
    MEDIA = 'media'
    CANCEL = 'cancel'
