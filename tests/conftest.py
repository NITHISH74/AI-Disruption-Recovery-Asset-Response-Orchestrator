import os
os.environ.update(APP_ENV='test',DB_BACKEND='sqlite',CHECKPOINTER='sqlite',CONTROLLER_EMAIL='controller@syncria.ai',
                  CONTROLLER_PASSWORD='test-secret',ENABLE_FORECAST='0',ENABLE_WEATHER='0')

# Never inherit developer credentials in offline tests, including subprocesses.
os.environ['PYTHON_DOTENV_DISABLED']='1'
for name in ('DATABASE_URL','SUPABASE_URL','SUPABASE_SERVICE_ROLE_KEY','GRAPHIFY_MCP_TOKEN','GRAPHIFY_MCP_URL','GEMINI_API_KEY','OPENROUTER_API_KEY','GROQ_API_KEY','ANTHROPIC_API_KEY','OPENAI_API_KEY'):
    os.environ.pop(name,None)
