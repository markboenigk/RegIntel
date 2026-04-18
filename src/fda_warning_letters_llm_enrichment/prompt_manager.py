"""
Prompt Manager for FDA Warning Letters LLM Processing
Supports loading prompts from multiple YAML files
"""
import logging
import yaml
import os
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

class PromptManager:
    """Prompt manager that loads prompts from YAML files"""
    
    def __init__(self, yaml_file_path: Optional[str] = None):
        if yaml_file_path is None:
            # Default to structured_extraction.yaml in llm_prompts directory
            base_dir = os.path.dirname(os.path.abspath(__file__))
            default_path = os.path.join(base_dir, "llm_prompts", "structured_extraction.yaml")
            self.yaml_file_path = default_path
        else:
            self.yaml_file_path = yaml_file_path
        self.prompts_data = self._load_prompts()
        
    def _load_prompts(self) -> Dict[str, Any]:
        """Load prompts from YAML file"""
        yaml_prompts = self._load_yaml_prompts()
        if yaml_prompts:
            logger.info(f"✅ Loaded prompts from YAML file: {self.yaml_file_path}")
            return yaml_prompts
        
        # If YAML fails, return empty structure
        logger.error(f"❌ Failed to load prompts from YAML file: {self.yaml_file_path}")
        return {
            'config': {'model': 'gpt-4o-mini', 'max_tokens': 4000, 'temperature': 0.1},
            'prompts': {},
            'extraction_function': {}
        }
    
    def _load_yaml_prompts(self) -> Optional[Dict[str, Any]]:
        """Load prompts from YAML file"""
        try:
            if not os.path.exists(self.yaml_file_path):
                logger.error(f"YAML file not found: {self.yaml_file_path}")
                return None
            
            with open(self.yaml_file_path, 'r') as f:
                prompts = yaml.safe_load(f)
            
            # Validate basic structure
            if not isinstance(prompts, dict):
                logger.error("Invalid YAML structure: root must be a dictionary")
                return None
            
            if 'prompts' not in prompts:
                logger.error("Invalid YAML structure: missing 'prompts' key")
                return None
            
            logger.info(f"✅ Successfully loaded prompts from YAML: {prompts.get('metadata', {}).get('name', 'Unknown')}")
            return prompts
            
        except yaml.YAMLError as e:
            logger.error(f"YAML parsing error: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Error loading YAML file: {str(e)}")
            return None
    
    def get_prompt(self, version: Optional[str] = None) -> Dict[str, Any]:
        """Get prompt configuration (version parameter kept for backward compatibility)"""
        # Combine config, prompts, and extraction_function into a single config dict
        config = self.prompts_data.get('config', {})
        prompts = self.prompts_data.get('prompts', {})
        extraction_function = self.prompts_data.get('extraction_function', {})
        
        # Merge all into a single config dict
        prompt_config = {
            **config,
            **prompts,
            **extraction_function,
            'metadata': self.prompts_data.get('metadata', {})
        }
        
        logger.info(f"Using prompt: {prompt_config.get('metadata', {}).get('name', 'Unknown')}")
        return prompt_config
    
    def get_system_prompt(self, version: Optional[str] = None) -> str:
        """Get system prompt"""
        prompts = self.prompts_data.get('prompts', {})
        return prompts.get('system_prompt', '')
    
    def get_user_prompt(self, version: Optional[str] = None, **kwargs) -> str:
        """Get formatted user prompt"""
        prompts = self.prompts_data.get('prompts', {})
        template = prompts.get('user_prompt_template', '')
        
        try:
            return template.format(**kwargs)
        except KeyError as e:
            logger.error(f"Missing required parameter for user prompt: {e}")
            return template
    
    def get_function_definition(self, version: Optional[str] = None) -> Dict[str, Any]:
        """Get function definition for OpenAI function calling"""
        extraction_function = self.prompts_data.get('extraction_function', {})
        
        # Define field types matching the YAML structure
        field_types = {
            # Core facts extraction fields
            'company_name': {'type': 'string', 'description': 'Company name'},
            'letter_date': {'type': 'string', 'description': 'Date of the warning letter (YYYY-MM-DD format)'},
            'facility_address': {'type': 'string', 'description': 'Facility address'},
            'basis_for_violation': {'type': 'string', 'description': 'Basis for violation (e.g., facility inspection, website review, sample analysis)'},
            'inspection_start_date': {'type': 'string', 'description': 'Inspection start date (YYYY-MM-DD format)'},
            'inspection_end_date': {'type': 'string', 'description': 'Inspection end date (YYYY-MM-DD format)'},
            'response_deadline': {'type': 'string', 'description': 'Response deadline (specific timeframe given)'},

            # Legacy structured extraction fields (for backward compatibility)
            'product_names_cited': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Product names cited in the letter'},
            'product_category': {'type': 'string', 'description': 'Product category as classified in the letter'},
            'affected_lot_batch_numbers': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Affected lot/batch numbers if any'},
            'websites_cited': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Websites/URLs cited'},
            'repeat_violation_mentions': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Repeat violation mentions with direct quotes'},
            'company_response_dates': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Company response dates'},

            # Violations extraction fields
            'violations': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'properties': {
                        'description': {'type': 'string', 'description': 'The violation finding in neutral third-person format — one unique violation per entry'},
                        'cfr_citation': {'type': 'string', 'description': 'Primary CFR/FD&C citation for this finding (optional)'},
                        'severity': {'type': 'string', 'enum': ['critical', 'major', 'minor', 'administrative'], 'description': 'Severity level of this violation'},
                        'severity_basis': {'type': 'string', 'description': 'One sentence explaining why this severity was assigned'}
                    },
                    'required': ['description', 'severity', 'severity_basis']
                },
                'description': 'Deduplicated list of unique violations, each as a structured object with severity classification'
            },
            'overall_case_severity': {'type': 'string', 'enum': ['critical', 'high', 'medium', 'low'], 'description': 'Highest risk level present across all violations for fast filtering'},
            'testing_scope_failures': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific gaps where testing was performed on wrong scope (components vs finished product, surrogate vs actual process)'},
            'required_actions': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific required actions (itemized list), in third-person format'},
            'potential_enforcement_actions': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Stated potential enforcement actions'},
            'specific_data_evidence': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific data/evidence cited (data points, OOS results, lot numbers, contamination levels, etc.)'},
            'company_response_summary': {'type': 'string', 'description': 'Summary of company prior response addressed in the letter'},
            'fda_assessment_of_response': {'type': 'string', 'description': "FDA's assessment of company response (direct quotations)"},
            'response_gaps_identified': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific deficiencies FDA identified in company response'},
            'current_remediation_status': {'type': 'string', 'description': 'What remediation has already occurred or been acknowledged'},
            'outstanding_issues': {'type': 'array', 'items': {'type': 'string'}, 'description': 'What remains unresolved from FDA perspective'},

            # Citation extraction fields
            'cfr_citations_raw': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Raw CFR citations exactly as written in the source text (no normalization)'},
            'fdc_act_citations_raw': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Raw FD&C Act citations exactly as written in the source text (no normalization)'},
            'usc_citations_raw': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Raw U.S.C. citations exactly as written in the source text (no normalization)'},
            'cfr_citations': {'type': 'array', 'items': {'type': 'string'}, 'description': 'CFR (Code of Federal Regulations) citations normalized to section number format (e.g., "211.192", "58.31(f)", "211" for parts) - remove "21 CFR" prefix for database joining'},
            'fdc_act_citations': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'properties': {
                        'section': {'type': 'string', 'description': 'Section number (e.g., "201", "301", "502") - required'},
                        'subsection': {'type': ['string', 'null'], 'description': 'Subsection designation if present (e.g., "(a)", "(d)"), null if not present'},
                        'paragraph': {'type': ['string', 'null'], 'description': 'Paragraph designation if present (e.g., "(1)", "(2)"), null if not present'},
                        'subparagraph': {'type': ['string', 'null'], 'description': 'Subparagraph designation if present (e.g., "(A)", "(B)"), null if not present'},
                        'clause': {'type': ['string', 'null'], 'description': 'Clause designation if present (e.g., "(i)", "(ii)"), null if not present'},
                        'full_citation': {'type': 'string', 'description': 'Complete citation string for reference (e.g., "Sec. 301(a)", "Sec. 201(g)(1)")'}
                    },
                    'required': ['section', 'full_citation']
                },
                'description': 'FD&C Act citations as structured objects with separate section, subsection, paragraph, subparagraph, and clause components for database joining'
            },
            'usc_citations': {'type': 'array', 'items': {'type': 'string'}, 'description': 'U.S.C. (United States Code) citations (e.g., "21 U.S.C. 321", "21 U.S.C. 355(a)") - extract exactly as written'},
            'statutory_citations': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Statutory citations (FD&C Act, U.S.C.) - DEPRECATED: use fdc_act_citations and usc_citations instead'},
            'other_regulatory_references': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Other regulatory references'},

            # Summary generation fields
            'executive_summary': {'type': 'string', 'description': 'Executive summary (2-3 sentences)'},
            'key_violations_summary': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Key violations summary (3-5 bullet points)'},
            'compliance_requirements_summary': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Compliance requirements summary (3-5 bullet points)'},
            'risk_assessment_summary': {'type': 'string', 'description': 'Risk assessment summary (2-3 sentences)'},
            'additional_context': {'type': 'string', 'description': 'Additional context or notes'},

            # Regulatory intelligence extraction fields
            'facility_fei_number': {'type': 'string', 'description': 'FDA Establishment Identifier (FEI) - 10-digit number'},
            'duns_number': {'type': 'string', 'description': 'DUNS number if mentioned (9-digit number)'},
            'is_repeat_violation': {'type': 'boolean', 'description': 'TRUE only if letter explicitly references a prior FDA Warning Letter or Consent Decree — Form 483 observations alone do NOT qualify'},
            'is_repeat_483_observation': {'type': 'boolean', 'description': 'TRUE if the letter references a repeat observation from a prior Form 483 inspection report (distinct from a prior Warning Letter)'},
            'prior_violation_references': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Exact quotes mentioning prior inspections, previous warning letters, or repeat observations with dates'},
            'prior_warning_letter_dates': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Dates of previous warning letters mentioned'},
            'inspection_type': {'type': 'string', 'description': 'Inspection type: routine, for-cause, follow-up, pre-approval, or Not Stated'},
            'inspection_program': {'type': 'string', 'description': 'Specific FDA inspection program (e.g., BIMO, cGMP, ORA)'},
            'cited_guidance_documents': {'type': 'array', 'items': {'type': 'string'}, 'description': 'FDA guidance documents, industry standards, or compendia referenced (e.g., USP <797>, ICH Q7)'},
            'technical_failure_details': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific technical/scientific failures with quantitative data'},
            'contamination_types': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific organisms, particles, or contaminants identified'},
            'oos_oot_results': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Out-of-specification or out-of-trend results with actual values'},
            'test_method_failures': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific analytical or testing failures'},
            'environmental_monitoring_failures': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific environmental excursions with data'},
            'stability_failures': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific stability study failures with timepoints and results'},
            'product_names': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Specific product names mentioned for cross-letter tracking'},
            'ndc_nda_anda_numbers': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Drug application or NDC numbers'},
            'enforcement_escalation_indicators': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Phrases indicating enforcement escalation (e.g., "pattern of violations", "repeated failure")'},
            'prior_consent_decree': {'type': 'boolean', 'description': 'Whether an existing consent decree is mentioned'},
            'prior_warning_letters_count': {'type': 'integer', 'description': 'Number of prior warning letters mentioned'},
            'form_483_history': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Prior Form 483 observations mentioned'},
            'import_alert_status': {'type': 'string', 'description': 'Any import alert status mentioned'},
            'management_failure_indicators': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Signals that FDA does not trust the company to remediate independently (inadequate CAPAs, outside consultant required, systemic quality failure)'},
            'fda_response_tone': {'type': 'string', 'enum': ['directive', 'suggestive', 'dismissive', 'acknowledged', 'Not Stated'], 'description': "FDA's overall tone toward the company's submitted response or remediation plan"}
        }
        
        # Build properties
        properties = {}
        required_fields = extraction_function.get('required_fields', [])
        optional_fields = extraction_function.get('optional_fields', [])
        
        # Add required fields
        for field in required_fields:
            if field in field_types:
                properties[field] = field_types[field]
            else:
                # Fallback for unknown fields
                logger.warning(f"Unknown required field: {field}, using default type")
                properties[field] = {'type': 'string', 'description': f'{field.replace("_", " ").title()}'}
        
        # Add optional fields
        for field in optional_fields:
            if field in field_types:
                properties[field] = field_types[field]
            else:
                # Fallback for unknown fields
                logger.warning(f"Unknown optional field: {field}, using default type")
                properties[field] = {'type': 'string', 'description': f'{field.replace("_", " ").title()}'}
        
        return {
            "name": extraction_function.get('function_name', 'extract_fda_warning_letter_structured_fields'),
            "description": extraction_function.get('function_description', 'Extract precise structured fields from FDA warning letter with minimal interpretation'),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required_fields
            }
        }
    
    def get_model_config(self, version: Optional[str] = None) -> Dict[str, Any]:
        """Get model configuration"""
        config = self.prompts_data.get('config', {})
        return {
            'model': config.get('model', 'gpt-4o-mini'),
            'max_tokens': config.get('max_tokens', 4000),
            'temperature': config.get('temperature', 0.1)
        }
    
    def list_available_versions(self) -> Dict[str, str]:
        """List all available prompt versions (kept for backward compatibility)"""
        metadata = self.prompts_data.get('metadata', {})
        version = self.prompts_data.get('version', '1.0')
        return {version: metadata.get('name', 'Unknown')}
    
    def set_current_version(self, version: str) -> bool:
        """Set current prompt version (kept for backward compatibility, no-op for flat structure)"""
        logger.info(f"Version parameter ignored - using flat YAML structure")
        return True


def get_prompt_manager(prompt_file: str = None) -> PromptManager:
    """Helper function to get prompt manager instance with specific prompt file"""
    if prompt_file:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        prompt_path = os.path.join(base_dir, "llm_prompts", prompt_file)
        return PromptManager(prompt_path)
    return PromptManager()

