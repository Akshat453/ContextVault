import yaml
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from django.conf import settings
from apps.accounts.permissions import IsAdminOrgConfigAccess
from .models import OrgConfig
from apps.core.org_config import load_org_config


class OrgConfigView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def get(self, request):
        config = OrgConfig.objects.filter(is_active=True).first()
        if not config:
            return Response({"configured": False, "message": "No active org config found."})
        return Response({
            "configured": True,
            "uploaded_at": config.uploaded_at.isoformat(),
            **config.config_json
        })

    def delete(self, request):
        OrgConfig.objects.filter(is_active=True).update(is_active=False)
        return Response({"message": "Org config cleared"})


class OrgConfigUploadView(APIView):
    permission_classes = [IsAdminOrgConfigAccess]

    def post(self, request):
        # We accept both YAML file (for human upload from UI) 
        # and JSON body (for programmatic inline edits from the settings page).
        parsed_config = None
        
        if request.content_type and 'multipart/form-data' in request.content_type:
            config_file = request.FILES.get('config_file')
            if not config_file:
                return Response({"error": "Missing config_file field in form data"}, status=status.HTTP_400_BAD_REQUEST)
            try:
                content = config_file.read().decode('utf-8')
                parsed_config = yaml.safe_load(content)
            except yaml.YAMLError as e:
                return Response({"error": f"Invalid YAML: {str(e)}"}, status=status.HTTP_400_BAD_REQUEST)
        else:
            parsed_config = request.data

        if not isinstance(parsed_config, dict):
            return Response({"error": "Invalid configuration format"}, status=status.HTTP_400_BAD_REQUEST)

        # Validate structure
        org = parsed_config.get('organisation')
        if not org or not isinstance(org, dict):
            return Response({"error": "Missing required key: organisation"}, status=status.HTTP_400_BAD_REQUEST)
        if not org.get('name') or not isinstance(org.get('name'), str):
            return Response({"error": "Missing required key: organisation.name"}, status=status.HTTP_400_BAD_REQUEST)
        
        teams = org.get('teams')
        if teams is None or not isinstance(teams, list):
            return Response({"error": "Missing required key: organisation.teams"}, status=status.HTTP_400_BAD_REQUEST)
        for team in teams:
            if not isinstance(team, dict) or 'name' not in team:
                return Response({"error": "Each team must have a 'name' key"}, status=status.HTTP_400_BAD_REQUEST)
        
        terminology = org.get('terminology')
        if terminology is None or not isinstance(terminology, dict):
            return Response({"error": "Missing required key: organisation.terminology"}, status=status.HTTP_400_BAD_REQUEST)

        # Write YAML temporarily to trigger load_org_config (which loads from file)
        # This synchronizes the database config with the filesystem config path
        # expected by other components in the system.
        with open(settings.ORG_CONFIG_PATH, 'w') as f:
            yaml.dump(parsed_config, f)
            
        load_org_config.cache_clear()
        
        # Save to DB
        new_config = OrgConfig.objects.create(config_json=parsed_config, is_active=True)
        
        return Response(parsed_config, status=status.HTTP_201_CREATED)
