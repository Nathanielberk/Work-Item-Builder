
# Configuration
# SECURITY: Set these via environment variables or Streamlit secrets
personal_access_token = ''  # REMOVED: Use environment variable AZURE_DEVOPS_PAT
organization_url = 'https://dev.azure.com/willowdev'
project = 'CSD'

import streamlit as st
from azure.devops.connection import Connection
from msrest.authentication import BasicAuthentication
from azure.devops.v7_0.work_item_tracking.models import JsonPatchOperation
import json
import csv
import pandas as pd
from io import StringIO
import time

# Page configuration
st.set_page_config(
    page_title="Azure DevOps Work Item Creator",
    page_icon="📋",
    layout="wide"
)

# Initialize session state
if 'work_items_preview' not in st.session_state:
    st.session_state.work_items_preview = []
if 'creation_complete' not in st.session_state:
    st.session_state.creation_complete = False
if 'created_items' not in st.session_state:
    st.session_state.created_items = []

def load_buildings_from_csv(csv_file):
    """Load building names from uploaded CSV file"""
    buildings = []
    content = StringIO(csv_file.getvalue().decode("utf-8"))
    reader = csv.DictReader(content)
    for row in reader:
        building_name = list(row.values())[0].strip()
        if building_name:
            buildings.append(building_name)
    return buildings

def flatten_hierarchy(template_node, building_name, customer_name, parent_title=None, level=0):
    """
    Flatten the hierarchy into a list for preview
    Returns list of dicts with work item details
    """
    items = []
    
    # Replace placeholders in title
    title = template_node['title']
    title = title.replace('CustomerName', customer_name)
    title = title.replace('BuildingName', building_name)
    
    # Determine facility
    if template_node['type'] == 'Epic':
        facility = title
        epic_title = title
    else:
        facility = parent_title if parent_title else ''
        epic_title = parent_title
    
    # Create item dict
    item = {
        'level': level,
        'type': template_node['type'],
        'title': title,
        'area_path': template_node.get('area_path', ''),
        'state': template_node.get('state', 'New'),
        'facility': facility,
        'building': building_name,
        'parent_title': parent_title if parent_title else 'Root',
        'selected': True
    }
    items.append(item)
    
    # Process children
    for child in template_node.get('children', []):
        items.extend(flatten_hierarchy(child, building_name, customer_name, epic_title, level + 1))
    
    return items

def create_work_item(wit_client, project, item_type, title, area_path, state, facility, parent_url=None):
    """Create a work item in Azure DevOps"""
    document = [
        JsonPatchOperation(op='add', path='/fields/System.Title', value=title),
        JsonPatchOperation(op='add', path='/fields/System.AreaPath', value=area_path),
        JsonPatchOperation(op='add', path='/fields/System.State', value=state)
    ]
    
    if facility:
        facility_field = 'Custom.Facility'
        document.append(
            JsonPatchOperation(op='add', path=f'/fields/{facility_field}', value=facility)
        )
    
    if parent_url:
        document.append(
            JsonPatchOperation(
                op='add',
                path='/relations/-',
                value={
                    'rel': 'System.LinkTypes.Hierarchy-Reverse',
                    'url': parent_url
                }
            )
        )
    
    work_item = wit_client.create_work_item(
        document=document,
        project=project,
        type=item_type
    )
    return work_item

def create_hierarchy_from_list(wit_client, project, items_df, parent_work_item_url=None):
    """Create work items from the approved list"""
    created_items = []
    parent_map = {}  # Track created items by (building, title) for parent linking
    
    for idx, row in items_df.iterrows():
        if not row['selected']:
            continue
        
        # Determine parent URL
        parent_url = None
        if row['level'] == 0:
            parent_url = parent_work_item_url
        else:
            parent_key = (row['building'], row['parent_title'])
            parent_url = parent_map.get(parent_key)
        
        try:
            work_item = create_work_item(
                wit_client=wit_client,
                project=project,
                item_type=row['type'],
                title=row['title'],
                area_path=row['area_path'],
                state=row['state'],
                facility=row['facility'],
                parent_url=parent_url
            )
            
            # Store in parent map
            parent_map[(row['building'], row['title'])] = work_item.url
            
            created_items.append({
                'id': work_item.id,
                'type': row['type'],
                'title': row['title'],
                'building': row['building'],
                'url': work_item._links.additional_properties['html']['href']
            })
            
        except Exception as e:
            st.error(f"Error creating {row['type']} '{row['title']}': {str(e)}")
            created_items.append({
                'id': 'ERROR',
                'type': row['type'],
                'title': row['title'],
                'building': row['building'],
                'error': str(e)
            })
    
    return created_items

# App Title
st.title("📋 Azure DevOps Work Item Creator")
st.markdown("---")

# Sidebar for configuration
with st.sidebar:
    st.header("⚙️ Configuration")
    
    pat_token = st.text_input("Personal Access Token", type="password", help="Your Azure DevOps PAT")
    organization = st.text_input("Organization", value="willowdev")
    project = st.text_input("Project Name", help="Your Azure DevOps project name")
    
    st.markdown("---")
    
    parent_work_item_id = st.text_input("Parent Work Item ID", help="ID of the parent for all epics (optional)")
    customer_name = st.text_input("Customer Name", help="Replaces 'CustomerName' in templates")
    
    st.markdown("---")
    st.caption("📄 Upload Files")

# Main content area with tabs
tab1, tab2, tab3, tab4 = st.tabs(["📤 Upload", "👀 Review & Edit", "✅ Approve", "📊 Results"])

with tab1:
    st.header("Upload Template and Buildings")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.subheader("Work Item Template (JSON)")
        template_file = st.file_uploader("Upload JSON template", type=['json'], key="template")
        
        if template_file:
            try:
                template = json.load(template_file)
                st.success("✅ Template loaded successfully")
                st.json(template, expanded=False)
            except Exception as e:
                st.error(f"Error loading template: {str(e)}")
    
    with col2:
        st.subheader("Buildings List (CSV)")
        csv_file = st.file_uploader("Upload buildings CSV", type=['csv'], key="buildings")
        
        if csv_file:
            try:
                buildings = load_buildings_from_csv(csv_file)
                st.success(f"✅ Loaded {len(buildings)} buildings")
                st.write("**Buildings:**")
                for building in buildings:
                    st.write(f"- {building}")
            except Exception as e:
                st.error(f"Error loading CSV: {str(e)}")
    
    st.markdown("---")
    
    if st.button("🔄 Generate Preview", type="primary", use_container_width=True):
        if not all([template_file, csv_file, customer_name]):
            st.error("⚠️ Please provide template, buildings CSV, and customer name")
        else:
            with st.spinner("Generating preview..."):
                all_items = []
                
                # Handle both single epic and multiple epics
                if template['type'] == 'Epic':
                    epics_to_process = [template]
                else:
                    epics_to_process = template.get('children', [])
                
                # Generate preview for each building
                for building in buildings:
                    for epic_template in epics_to_process:
                        if epic_template['type'] == 'Epic':
                            items = flatten_hierarchy(epic_template, building, customer_name)
                            all_items.extend(items)
                
                st.session_state.work_items_preview = all_items
                st.success(f"✅ Generated preview of {len(all_items)} work items")
                st.info("👉 Go to 'Review & Edit' tab to view and modify")

with tab2:
    st.header("Review & Edit Work Items")
    
    if not st.session_state.work_items_preview:
        st.info("📤 Please upload files and generate preview in the 'Upload' tab first")
    else:
        # Convert to DataFrame for editing
        df = pd.DataFrame(st.session_state.work_items_preview)
        
        # Summary statistics
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.metric("Total Items", len(df))
        with col2:
            st.metric("Epics", len(df[df['type'] == 'Epic']))
        with col3:
            st.metric("User Stories", len(df[df['type'] == 'User Story']))
        with col4:
            st.metric("Tasks", len(df[df['type'] == 'Task']))
        
        st.markdown("---")
        
        # Filters
        col1, col2 = st.columns(2)
        with col1:
            building_filter = st.multiselect(
                "Filter by Building",
                options=df['building'].unique(),
                default=df['building'].unique()
            )
        with col2:
            type_filter = st.multiselect(
                "Filter by Type",
                options=df['type'].unique(),
                default=df['type'].unique()
            )
        
        # Apply filters
        filtered_df = df[
            (df['building'].isin(building_filter)) &
            (df['type'].isin(type_filter))
        ]
        
        st.markdown("---")
        
        # Editable table
        st.subheader("Work Items Preview")
        st.caption("✏️ Click on cells to edit. Use checkboxes to select/deselect items for creation.")
        
        edited_df = st.data_editor(
            filtered_df,
            column_config={
                "selected": st.column_config.CheckboxColumn("Create?", default=True),
                "level": st.column_config.NumberColumn("Level", disabled=True),
                "type": st.column_config.TextColumn("Type", disabled=True),
                "title": st.column_config.TextColumn("Title", width="large"),
                "facility": st.column_config.TextColumn("Facility", width="medium"),
                "building": st.column_config.TextColumn("Building", disabled=True),
                "area_path": st.column_config.TextColumn("Area Path", width="medium"),
                "state": st.column_config.SelectboxColumn("State", options=["New", "Active", "Resolved", "Closed"]),
                "parent_title": st.column_config.TextColumn("Parent", disabled=True)
            },
            hide_index=True,
            use_container_width=True,
            height=500
        )
        
        # Update session state with edits
        # Merge edits back to full dataframe
        for idx in edited_df.index:
            if idx in df.index:
                for col in edited_df.columns:
                    df.at[idx, col] = edited_df.at[idx, col]
        
        st.session_state.work_items_preview = df.to_dict('records')
        
        st.success("✅ Changes saved automatically")

with tab3:
    st.header("Approve & Create Work Items")
    
    if not st.session_state.work_items_preview:
        st.info("📤 Please generate preview first in the 'Upload' tab")
    else:
        df = pd.DataFrame(st.session_state.work_items_preview)
        selected_df = df[df['selected'] == True]
        
        # Summary
        st.subheader("📊 Creation Summary")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("Total Selected", len(selected_df))
        with col2:
            st.metric("Buildings", selected_df['building'].nunique())
        with col3:
            st.metric("Epics", len(selected_df[selected_df['type'] == 'Epic']))
        
        st.markdown("---")
        
        # Final checks
        st.subheader("✅ Pre-Creation Checklist")
        
        checks = []
        checks.append(("PAT Token provided", bool(pat_token)))
        checks.append(("Project name provided", bool(project)))
        checks.append(("Customer name provided", bool(customer_name)))
        checks.append(("At least one item selected", len(selected_df) > 0))
        
        all_checks_pass = all([check[1] for check in checks])
        
        for check_name, check_status in checks:
            if check_status:
                st.success(f"✅ {check_name}")
            else:
                st.error(f"❌ {check_name}")
        
        st.markdown("---")
        
        # Confirmation
        if all_checks_pass:
            st.warning(f"⚠️ This will create **{len(selected_df)} work items** in Azure DevOps")
            
            confirm = st.checkbox("I have reviewed all items and am ready to create them")
            
            if st.button("🚀 Create All Work Items", type="primary", disabled=not confirm, use_container_width=True):
                # Setup connection
                try:
                    organization_url = f'https://dev.azure.com/{organization}'
                    credentials = BasicAuthentication('', pat_token)
                    connection = Connection(base_url=organization_url, creds=credentials)
                    wit_client = connection.clients.get_work_item_tracking_client()
                    
                    # Get parent work item URL if provided
                    parent_url = None
                    if parent_work_item_id:
                        parent_wi = wit_client.get_work_item(int(parent_work_item_id))
                        parent_url = parent_wi.url
                    
                    # Create work items with progress bar
                    progress_bar = st.progress(0)
                    status_text = st.empty()
                    
                    created_items = create_hierarchy_from_list(
                        wit_client, project, selected_df, parent_url
                    )
                    
                    progress_bar.progress(100)
                    status_text.text("✅ All work items created!")
                    
                    st.session_state.created_items = created_items
                    st.session_state.creation_complete = True
                    
                    st.success(f"🎉 Successfully created {len([i for i in created_items if i.get('id') != 'ERROR'])} work items!")
                    st.info("👉 Go to 'Results' tab to view details")
                    
                except Exception as e:
                    st.error(f"❌ Error: {str(e)}")
        else:
            st.error("⚠️ Please complete all checklist items before proceeding")

with tab4:
    st.header("Creation Results")
    
    if not st.session_state.creation_complete:
        st.info("📋 No work items created yet. Complete the process in the 'Approve' tab.")
    else:
        created_df = pd.DataFrame(st.session_state.created_items)
        
        # Summary metrics
        successful = len(created_df[created_df['id'] != 'ERROR'])
        failed = len(created_df[created_df['id'] == 'ERROR'])
        
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("✅ Successful", successful)
        with col2:
            st.metric("❌ Failed", failed)
        with col3:
            st.metric("📊 Total", len(created_df))
        
        st.markdown("---")
        
        # Results table
        st.subheader("Created Work Items")
        
        if 'url' in created_df.columns:
            st.data_editor(
                created_df,
                column_config={
                    "url": st.column_config.LinkColumn("Link", display_text="Open")
                },
                hide_index=True,
                use_container_width=True
            )
        else:
            st.dataframe(created_df, hide_index=True, use_container_width=True)
        
        # Download results
        csv_data = created_df.to_csv(index=False)
        st.download_button(
            label="📥 Download Results (CSV)",
            data=csv_data,
            file_name="created_work_items.csv",
            mime="text/csv",
            use_container_width=True
        )
        
        # Reset button
        if st.button("🔄 Start Over", use_container_width=True):
            st.session_state.work_items_preview = []
            st.session_state.creation_complete = False
            st.session_state.created_items = []
            st.rerun()