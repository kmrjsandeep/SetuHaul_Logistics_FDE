SELECT contact_id,facility_id,contact_role,email,phone FROM facility_contacts WHERE active_flag=1 AND (email IS NULL OR trim(email)='');
