from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication as BaseJWTAuthentication


class JWTAuthentication(BaseJWTAuthentication):
    """Rejects access tokens whose token-version claim ("tv") no longer matches the user's token_version,
    i.e. tokens issued before the last password change/reset. Tokens without the claim count as version 0."""
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if int(validated_token.get('tv', 0)) != user.token_version:
            raise AuthenticationFailed('Token is no longer valid; please log in again.', code='token_not_valid')
        return user
