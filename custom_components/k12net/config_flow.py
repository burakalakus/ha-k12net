import hashlib
from homeassistant import config_entries
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers import selector
import voluptuous as vol
from .const import DOMAIN,DEFAULT_AI,DEFAULT_PORTAL_ID
from .client import Client,AuthenticationError
class Flow(config_entries.ConfigFlow,domain=DOMAIN):
    VERSION=1
    async def async_step_user(self,user_input=None):
        errors={}
        if user_input is not None:
            if not user_input.get('allow_ai'):
                errors['base']='consent_required'
            elif self.hass.states.get(user_input['ai_entity']) is None:
                errors['base']='ai_unavailable'
            else:
                client=None
                try:
                    client=Client(user_input)
                    await client.unread()
                    await self.async_set_unique_id(hashlib.sha256((user_input['portal_subdomain']+':'+user_input['username'].casefold()).encode()).hexdigest())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title='K12Net School Tasks',data=user_input)
                except AuthenticationError: errors['base']='invalid_auth'
                except AbortFlow: raise
                except Exception: errors['base']='cannot_connect'
                finally:
                    if client: await client.close()
        data=user_input or {}
        fields={vol.Required('auth_subdomain',default=data.get('auth_subdomain','okul')):str,
                vol.Required('portal_subdomain',default=data.get('portal_subdomain','')):str,
                vol.Required('portal_id',default=data.get('portal_id',DEFAULT_PORTAL_ID)):str,
                vol.Required('username',default=data.get('username','')):str,
                vol.Required('password'):selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
                vol.Required('list_name',default=data.get('list_name','Okul')):str,
                vol.Required('ai_entity',default=data.get('ai_entity',DEFAULT_AI)):selector.EntitySelector(selector.EntitySelectorConfig(domain='ai_task')),
                vol.Required('poll_minutes',default=data.get('poll_minutes',30)):vol.All(vol.Coerce(int),vol.Range(min=15,max=1440)),
                vol.Required('lookback_days',default=data.get('lookback_days',7)):vol.All(vol.Coerce(int),vol.Range(min=1,max=30)),
                vol.Required('allow_ai',default=False):bool}
        return self.async_show_form(step_id='user',data_schema=vol.Schema(fields),errors=errors)
